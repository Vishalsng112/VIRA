"""Native supervised agent service."""
import importlib
import asyncio
import os
import sys
from pathlib import Path
from loguru import logger
from vira.agent.orchestration.mailbox import AgentMailbox
from vira.agent.orchestration.message_bus import AgentMessageBus
from vira.sdk import Capability, Manifest, ServiceComponent
from vira.agent.orchestration.workflow import WorkflowEngine
from vira.agent.plane import AgentPlane, AgentScheduler
from vira.agent.proactive import ProactiveScheduler
from vira.agent import versioning
from vira.agent.conversational_agent import ConversationalAgent
from vira.agent.profiles.loader import (
    load_definitions,
    merge_agent_sources,
    profile_expose_config,
    selectable_profiles,
)
from vira.agent.runtime.runtime import AgentRuntime
from vira.knowledge.memory.manager import MemoryManager
from vira.integrations.llm.manager import LLMManager
from vira.tools.core.executor import ToolExecutor
from vira.tools.core.registry import ToolRegistry
from vira.tools.mcp.connection import MCPServerConnection
from vira.tools import ToolPermission
from vira.execution.sandbox import SandboxManager
from vira.execution.sandbox import SandboxPolicy

from vira.knowledge.event_bridge import KnowledgeEventBridge
from vira.identity.auth import database
from vira.tools.mcp import store as mcp_store

try:
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client, StdioServerParameters
    MCP_AVAILABLE = True
except (ImportError, AttributeError) as e:
    MCP_AVAILABLE = False
    logger.warning(f"MCP SDK not available: {e}. MCP tools disabled.")


class AgentService(ServiceComponent):
    manifest = Manifest(
        id="service.agent_runtime",
        kind="service",
        version="1.0.0",
        provides=(
            Capability("agent.control", version=1, kind="port"),
            Capability("agent.runtime", version=1, kind="port"),
        ),
        permissions=(
            "agent.run", "agent.delegate", "llm.call", "memory.read",
            "memory.write", "knowledge.read", "knowledge.write",
        ),
    )

    def __init__(self, *, config_manager, supervisor, event_bus,
                 tool_service, memory_service, context_manager):
        self.name = "AgentService"
        self._running = False
        self._config_manager = config_manager
        self._supervisor = supervisor
        self._event_bus = event_bus
        self._tool_service = tool_service
        self._memory_service = memory_service
        self._context_manager = context_manager
        self._dispatcher = None
        self._scheduler = None
        self._security_manager = None

        # Own components
        self.registry = None
        self.plane = None
        self.router = None
        self.runtime_scheduler = None
        self.workflow_engine = None
        self.runtime = None
        self.proactive_scheduler = None

        # Tool components
        self.tool_registry = None
        self.tool_executor = None
        self.tool_api = None

        # MCP connections (managed by the registry)
        self._mcp_connections = []
        self._mcp_by_name = {}
        self.knowledge_event_bridge = None

    # ---- Component lifecycle ----
    async def start(self, ctx):
        ctx.services.provide("agent.control", self, owner=ctx.component_id)
        ctx.services.provide("agent.runtime", self, owner=ctx.component_id)
        try:
            if self._tool_service is not None:
                self.tool_registry = self._tool_service.registry
                self.tool_executor = self._tool_service
                self.tool_api = self._tool_service
                logger.info("Using supervised tool service")
            else:
                # Fallback for isolated module tests.
                self.tool_registry = ToolRegistry()
                approval_config = self._config_manager.get(
                    "security.approvals", {}) or {}
                policy_config = self._config_manager.get(
                    "security.policy", {}) or {}
                self.tool_executor = ToolExecutor(
                    self.tool_registry,
                    approval_config=approval_config,
                    policy_config=policy_config,
                )
                self.tool_api = self.tool_registry
                tool_root = (self._config_manager.get("tools", {}) or {}).get(
                    "workspace_root", ".")
                builtins = self.tool_registry.register_builtins(tool_root)
                logger.info("Registered {} domain tools", len(builtins))
                logger.debug("Domain tools: {}", builtins)
            sandbox_config = self._config_manager.get("sandbox", {}) or {}
            default_policy = SandboxPolicy.from_dict({
                key: sandbox_config[key]
                for key in SandboxPolicy.__dataclass_fields__
                if key in sandbox_config
            })
            sandbox_manager = SandboxManager(
                root=sandbox_config.get("root", "/AgentWorkspace"),
                bwrap_binary=sandbox_config.get("bwrap_binary", "bwrap"),
                default_policy=default_policy,
                readonly_mounts=sandbox_config.get("readonly_mounts") or [],
                workspace_root=self._config_manager.get("workspace.root"),
            )
            from vira.tools.packs.sandbox.manager import (
                configure_sandbox_manager,
            )
            configure_sandbox_manager(sandbox_manager)

            # --- MCP Connection with enhanced logging ---
            mcp_config = self._config_manager.get("mcp_server", {}) or {}

            if MCP_AVAILABLE and mcp_config and "command" in mcp_config:
                logger.info("Attempting to connect to MCP server...")
                try:
                    command = mcp_config["command"]
                    args = mcp_config.get("args", [])
                    if isinstance(command, list):
                        cmd = command[0]
                        args = command[1:] + args
                    else:
                        cmd = command

                    connection = MCPServerConnection.stdio(
                        name="mcp_server",
                        command=cmd,
                        args=args,
                        env=mcp_config.get("env")
                    )

                    perm_actions = mcp_config.get("permissions", ["read", "execute"])
                    default_perms = ToolPermission(actions=perm_actions)

                    registered = await self.tool_api.register_mcp_server(
                        connection=connection,
                        default_permissions=default_perms
                    )
                    self._mcp_connections.append(connection)
                    logger.info(f"Registered MCP tools: {registered}")

                except Exception as e:
                    logger.error(f"Failed to connect to MCP server: {e}")
                    # Continue without MCP tools
            else:
                logger.debug(
                    "No external MCP server configured; built-in domain tools are "
                    "registered in-process."
                )

            # Built-in read-only database MCP server. It gives the Chatbot
            # schema-aware SELECT access without exposing write operations.
            database_mcp = self._config_manager.get("database_mcp", {}) or {}
            if (
                MCP_AVAILABLE
                and database_mcp.get("enabled", False)
                and "database" not in self._mcp_by_name
            ):
                try:
                    command = database_mcp.get("command") or [
                        sys.executable,
                        "-m",
                        "vira.tools.mcp.servers.database.server",
                    ]
                    args = list(database_mcp.get("args") or [])
                    if isinstance(command, list):
                        cmd = command[0]
                        args = command[1:] + args
                    else:
                        cmd = command
                    child_env = {
                        str(key): str(value)
                        for key, value in {
                            **os.environ,
                            **(database_mcp.get("env") or {}),
                        }.items()
                    }
                    connection = MCPServerConnection.stdio(
                        name="database",
                        command=cmd,
                        args=args,
                        env=child_env,
                    )
                    registered = await self.tool_api.register_mcp_server(
                        connection,
                        default_permissions=ToolPermission(
                            actions=database_mcp.get(
                                "permissions", ["read", "execute"]
                            )
                        ),
                    )
                    self._mcp_connections.append(connection)
                    self._mcp_by_name["database"] = connection
                    logger.info("Registered database MCP tools: {}", registered)
                except Exception as exc:
                    logger.error("Failed to connect database MCP server: {}", exc)

            # Installed MCP marketplace servers (DB-backed allow-lists).
            if MCP_AVAILABLE:
                for record in mcp_store.list_servers(enabled_only=True):
                    try:
                        registered = await self.connect_mcp_server(record["id"])
                        logger.info("Connected MCP server {}: {}", record["name"], registered)
                    except Exception as exc:
                        logger.error("Failed to connect MCP server {}: {}", record["name"], exc)

            # Enable only generated tools that were explicitly approved and
            # enabled by an administrator. Drafts never execute.
            try:
                from vira.integrations.generated.service import sync_registry
                generated_tools = sync_registry(self.tool_registry)
                if generated_tools:
                    logger.info("Enabled generated tools: {}", generated_tools)
            except Exception as exc:
                logger.error("Failed to sync generated tools: {}", exc)

            # After registration, log a concise registry state.
            logger.info("Tool registry ready: {} tools", len(self.tool_registry.list()))
            logger.debug("Final tool registry: {}", self.tool_registry.list())

            self.agent_message_bus = AgentMessageBus()
            mailbox_config = self._config_manager.get("agent_mailbox", {}) or {}
            self.agent_mailbox = AgentMailbox(
                self.agent_message_bus,
                retention_days=int(mailbox_config.get("retention_days", 7)),
                poll_interval=float(mailbox_config.get(
                    "poll_interval_seconds", 1.0)),
            )

            try:
                # Create core services
                memory_manager = (
                    self._memory_service.manager
                    if self._memory_service is not None else MemoryManager())
                llm_manager = LLMManager()   # create before tool_registry?
                # Load LLM configuration
                llm_config = self._config_manager.get("llm", {})
                logger.debug(f"LLM configuration: {llm_config}")
                if llm_config:
                    default_model = llm_config.get("default_model")
                    for model_cfg in llm_config.get("models", []):
                        provider_name = model_cfg.get("provider")
                        if not provider_name:
                            continue
                        # Create provider using factory
                        from vira.integrations.llm.factory import create_provider
                        provider = create_provider(model_cfg)
                        # Register provider with the models it supports (list or single)
                        # Actually, we want to map the logical model name (e.g., "gpt-4") to the provider.
                        # In the config, the "name" field is the logical name, and "model" is the actual model string.
                        logical_name = model_cfg.get("name") or model_cfg["model"]
                        llm_manager.register_provider(provider_name, provider, [logical_name])
                        # Also register with actual model string as alias
                        # llm_manager.register_provider(provider_name, provider, [model_cfg["model"]])
                    # Set default model in manager (maybe store separately)
                    llm_manager.default_model = default_model
                else:
                    logger.warning("No LLM configuration found; agents will not be able to call LLM.")
            except Exception as e:
                logger.error(f"Failed to initialize LLM Manager: {e}")
                raise

            # Continue with runtime creation, now passing llm_manager
            self.runtime = AgentRuntime(
                memory_manager=memory_manager,
                llm_manager=llm_manager,   # already set
                tool_executor=self.tool_executor,
                context_manager=self._context_manager,
                agent_message_bus=self.agent_message_bus,
                agent_mailbox=self.agent_mailbox,
            )

            # Create the supervised agent plane.
            if self._supervisor is None:
                from vira.platform.kernel.supervisor import ComponentSupervisor
                self._supervisor = ComponentSupervisor()
            self.plane = AgentPlane(
                self._supervisor,
                self._event_bus,
                scheduler=AgentScheduler(max_concurrent=10,
                                         mailbox=self.agent_mailbox),
                agent_message_bus=self.agent_message_bus,
            )
            self.agent_mailbox.set_target_resolver(
                lambda event_type: self.plane.directory.snapshot.for_event(
                    event_type))
            self.agent_mailbox.set_local_agents(
                lambda: [record.agent_id for record in
                         self.plane.directory.records() if record.enabled])
            await self.agent_mailbox.start()
            self.registry = self
            self.runtime_scheduler = self.plane.scheduler
            self.router = self.plane.router
            self.workflow_engine = WorkflowEngine(
                self.runtime_scheduler, self.registry)
            await self._supervisor.start_component(
                self.plane.router_component.manifest.id)

            # Load agents from config and, when enabled, durable definitions.
            workspace = (
                self._config_manager.get("tools.workspace_root")
                or self._config_manager.get("workspace.root")
                or os.getcwd()
            )
            profiles_dir = self._config_manager.get("agent_policy.profiles_dir")
            available_definitions = load_definitions(
                extra_dirs=[profiles_dir] if profiles_dir else [],
                workspace=str(workspace))
            load_persisted = bool(
                self._config_manager.get("agent_policy.load_persisted_agents",
                                         False))
            if not load_persisted:
                logger.info("Skipping persisted agent definitions; "
                            "agent_policy.load_persisted_agents is false")
            agents_cfg = merge_agent_sources(
                self._config_manager.get("agents", []) or [],
                database.list_agent_definitions() if load_persisted else [],
                load_persisted=load_persisted,
            )
            allowed_modules = self._config_manager.get(
                "agent_policy.allowed_modules",
                ["vira.agent"],
            )
            logger.info(
                "Loading {} agent(s): {}",
                len(agents_cfg),
                ", ".join(str(cfg.get("name") or cfg.get("agent_id") or "?")
                          for cfg in agents_cfg),
            )
            logger.debug("Agent configuration: {}", agents_cfg)
            for cfg in agents_cfg:
                logger.debug(f"Loading agent: {cfg.get('name')} with module {cfg.get('module')} and class {cfg.get('class')}")
                if not cfg.get("enabled", True):
                    logger.info(f"Skipping disabled AGENT: {cfg.get('name')}")
                    continue
                
                try:
                    module_name = cfg["module"]
                    if not any(
                        module_name == prefix or module_name.startswith(prefix + ".")
                        for prefix in allowed_modules
                    ):
                        raise PermissionError(
                            f"Agent module '{module_name}' is not allow-listed"
                        )
                    class_name = cfg["class"]
                    module = importlib.import_module(module_name)
                    agent_class = getattr(module, class_name)
                    agent_config = cfg.get("config", {})
                    profile = available_definitions.get(str(cfg.get("profile") or ""))
                    if profile is not None:
                        defaults = {
                            "system_prompt": profile.prompt,
                            "description": profile.description,
                            "policy": profile.policy,
                        }
                        if profile.model:
                            defaults["model"] = profile.model
                        if profile.temperature is not None:
                            defaults["temperature"] = profile.temperature
                        defaults.update(profile_expose_config(profile))
                        agent_config = {**defaults, **agent_config}
                    agent = agent_class(self.runtime, **agent_config)
                    if cfg.get("name"):
                        agent.name = str(cfg["name"])
                    if profile is not None:
                        agent.profile_name = profile.name
                    if cfg.get("agent_id"):
                        agent.agent_id = cfg["agent_id"]
                    if cfg.get("version"):
                        agent.version = cfg["version"]
                    await self.registry.register(agent)
                    definition_record = {
                        "agent_id": agent.agent_id,
                        "name": agent.name,
                        "version": getattr(agent, "version", "1.0.0"),
                        "module": module_name,
                        "class_name": class_name,
                        "description": agent.description,
                        "capabilities": [cap.model_dump() for cap in agent.capabilities],
                        "subscribed_events": agent.subscribed_events,
                        "config": agent_config,
                        "enabled": True,
                    }
                    database.upsert_agent_definition(definition_record)
                    try:
                        versioning.record_definition(
                            definition_record, source="startup")
                    except Exception as version_exc:
                        logger.warning(
                            "Could not record prompt version for {}: {}",
                            agent.agent_id, version_exc)
                    logger.info(f"Agent loaded: {cfg['name']} (ID: {agent.agent_id})")
                except Exception as e:
                    logger.error(f"Failed to load agent {cfg.get('name')}: {e}")
            await self._register_profiles(available_definitions)
            # Resume workflows that were running when the process stopped.
            if self.workflow_engine:
                resumed = await self.workflow_engine.resume_all()
                if resumed:
                    logger.info("Resumed {} durable workflow(s)", resumed)

            # Proactive agent schedules run in the same process/runtime as chat.
            scheduler_config = self._config_manager.get("agent_scheduler", {}) or {}
            if bool(scheduler_config.get("enabled", True)):
                self.proactive_scheduler = ProactiveScheduler(
                    self.registry,
                    self.runtime_scheduler,
                    config=scheduler_config,
                    notification_config=self._config_manager.get("notifications", {}) or {},
                )
                await self.proactive_scheduler.start()
            knowledge_cfg = self._config_manager.get("knowledge", {}) or {}
            self.knowledge_event_bridge = KnowledgeEventBridge(
                self._event_bus,
                poll_interval=float(knowledge_cfg.get(
                    "event_poll_seconds", 1.0)))
            await self.knowledge_event_bridge.start()
            self._running = True
            await super().start(ctx)
            logger.info("Agent service started")



        except Exception as e:
            logger.error(f"Failed to start agent service: {e}")
            self._running = False
            raise

    async def reload_profiles(self) -> None:
        """Pick up new primary profile files without a restart."""
        workspace = (
            self._config_manager.get("tools.workspace_root")
            or self._config_manager.get("workspace.root")
            or os.getcwd()
        )
        profiles_dir = self._config_manager.get("agent_policy.profiles_dir")
        await self._register_profiles(load_definitions(
            extra_dirs=[profiles_dir] if profiles_dir else [],
            workspace=str(workspace)))

    async def reload_agent(self, agent_id: str) -> bool:
        """Reload one persisted definition through the supervised agent plane.

        Used after an administrator saves or rolls back a prompt revision.  The
        component plane swaps the instance for new runs while in-flight runs
        finish on their previous epoch.
        """
        record = database.get_agent_definition(agent_id)
        if record is None:
            return False
        if not record.get("enabled", True):
            return bool(await self.set_enabled(agent_id, False))
        agent = self._agent_from_definition(record)
        if agent is None:
            return False
        if self.plane.directory.get(agent_id) is not None:
            await self.plane.update_agent(agent_id, agent)
        else:
            await self.plane.add_agent(agent)
        return True

    def _agent_from_definition(self, record: Dict[str, Any]):
        module_name = str(record["module"])
        allowed_modules = self._config_manager.get(
            "agent_policy.allowed_modules", ["vira.agent"])
        if not any(
            module_name == prefix or module_name.startswith(prefix + ".")
            for prefix in allowed_modules
        ):
            raise PermissionError(
                f"Agent module '{module_name}' is not allow-listed")
        module = importlib.import_module(module_name)
        agent_class = getattr(module, record["class_name"])
        config = dict(record.get("config") or {})
        agent = agent_class(self.runtime, **config)
        agent.agent_id = record["agent_id"]
        if record.get("version"):
            agent.version = record["version"]
        return agent

    def _profile_config(self, definition, agent_id: str) -> Dict[str, Any]:
        config = {
            "name": definition.name,
            "description": definition.description,
            "system_prompt": definition.prompt,
            "agent_id": agent_id,
            "profile_name": definition.name,
            "role": "profile",
            "capability_name": f"chat.{definition.name}",
            "policy": definition.policy,
            "model": definition.model,
            "max_steps": definition.max_steps,
            "max_tokens": definition.max_tokens or int(
                self._config_manager.get(
                    "agent_policy.profile_max_tokens", 8192)),
            "verification": definition.verification,
            "learn_lessons": True,
            "delegation": True,
            "background_subagents": True,
        }
        if definition.temperature is not None:
            config["temperature"] = definition.temperature
        profiles_dir = self._config_manager.get("agent_policy.profiles_dir")
        if profiles_dir:
            config["definitions_dir"] = profiles_dir
        config.update(profile_expose_config(definition))
        return config

    async def _register_profiles(self, definitions: dict) -> None:
        """Create, update and remove primary markdown profiles live."""
        instances = self.registry._agent_instances.values()
        existing = {agent.agent_id for agent in instances}
        existing_names = {agent.name for agent in instances}
        existing_profiles = {
            agent.agent_id: agent for agent in instances
            if getattr(agent, "profile_name", None)}
        selected = selectable_profiles(definitions)
        for name, definition in selected.items():
            agent_id = f"profile:{name}"
            config = self._profile_config(definition, agent_id)
            try:
                if agent_id in existing_profiles:
                    agent = ConversationalAgent(self.runtime, config)
                    agent.profile_name = definition.name
                    if self.plane is not None:
                        await self.plane.update_agent(agent_id, agent)
                    existing_profiles.pop(agent_id, None)
                    logger.info("Profile agent refreshed: {} ({})", definition.name, agent_id)
                    continue
                if agent_id in existing or definition.name in existing_names:
                    continue
                agent = ConversationalAgent(self.runtime, config)
                agent.profile_name = definition.name
                await self.registry.register(agent)
                existing.add(agent_id)
                logger.info("Profile agent loaded: {} ({})", definition.name, agent_id)
            except Exception as exc:
                logger.error("Failed to load profile agent {}: {}", name, exc)

        for agent_id in list(existing_profiles):
            try:
                await self.unregister(agent_id)
                logger.info("Profile agent removed: {}", agent_id)
            except Exception as exc:
                logger.warning("Failed to remove stale profile {}: {}", agent_id, exc)

        default_name = str(
            self._config_manager.get("agent_policy.default_agent", "chatbot"))
        matched = False
        for agent in self.registry._agent_instances.values():
            if not isinstance(agent, ConversationalAgent):
                continue
            is_default = default_name in (
                agent.agent_id, agent.name, getattr(agent, "role", None))
            agent.is_default_agent = is_default
            matched = matched or is_default
        if not matched:
            for agent in self.registry._agent_instances.values():
                if isinstance(agent, ConversationalAgent) and (
                        agent.agent_id == "chatbot"
                        or agent.name.lower() == "chatagent"):
                    agent.is_default_agent = True
                    break

    async def connect_mcp_server(self, server_id: str) -> list:
        """Connect an installed MCP server and register its tools."""
        if not MCP_AVAILABLE:
            raise RuntimeError("MCP SDK not available")
        record = mcp_store.get_server(server_id)
        if record is None:
            raise ValueError("MCP server not found")
        name = record["name"]
        if name in self._mcp_by_name:
            return [tool for tool in self.tool_registry.list() if tool.startswith(f"{name}.")]
        if record["transport"] == "http":
            if not record.get("url"):
                raise ValueError("HTTP MCP server requires a url")
            connection = MCPServerConnection.http(name=name, url=record["url"])
        else:
            if not record.get("command"):
                raise ValueError("stdio MCP server requires a command")
            connection = MCPServerConnection.stdio(
                name=name,
                command=record["command"],
                args=list(record.get("args") or []),
                env=dict(record.get("env") or {}) or None,
            )
        permissions = ToolPermission(actions=record.get("permissions") or ["read", "execute"])
        registered = await self.tool_api.register_mcp_server(
            connection,
            default_permissions=permissions,
            allowed_tools=record.get("allowed_tools"),
            denied_tools=record.get("denied_tools"),
        )
        self._mcp_connections.append(connection)
        self._mcp_by_name[name] = connection
        return registered

    async def disconnect_mcp_server(self, server_id: str) -> bool:
        record = mcp_store.get_server(server_id)
        if record is None:
            raise ValueError("MCP server not found")
        name = record["name"]
        connection = self._mcp_by_name.pop(name, None)
        if self.tool_registry:
            self.tool_api.remove_by_provider(name)
        if connection is not None:
            try:
                self._mcp_connections.remove(connection)
            except ValueError:
                pass
            await connection.close()
            return True
        return False

    async def stop(self):
        self._running = False

        mailbox = getattr(self, "agent_mailbox", None)
        if mailbox is not None:
            await mailbox.stop()

        bridge = getattr(self, "knowledge_event_bridge", None)
        if bridge is not None:
            await bridge.stop()
            self.knowledge_event_bridge = None

        if self.proactive_scheduler:
            await self.proactive_scheduler.stop()
            self.proactive_scheduler = None

        # Drain and remove all supervised agents, then the router.
        if self.registry:
            for meta in await self.registry.list_agents():
                await self.registry.unregister(meta.agent_id)
        if self.plane is not None and self._supervisor is not None:
            await self._supervisor.unregister_component(
                self.plane.router_component.manifest.id)
        self.router = None
        self.registry = None
        self.plane = None

        # Close all MCP connections via the registry (this will also close the sessions)
        if self.tool_registry:
            await self.tool_api.close_all()

        # Clear references
        self._mcp_connections.clear()
        self._mcp_by_name.clear()
        self.tool_registry = None
        self.tool_executor = None
        self.tool_api = None
        await super().stop()
        logger.info("Agent service stopped")


    # ------------------------------------------------------- control port
    @property
    def _agent_instances(self):
        return {
            record.agent_id: record.agent
            for record in self.plane.directory.records()
        }

    def _metadata(self, record):
        from vira.agent.orchestration.types import AgentMetadata, AgentState
        import time
        state = getattr(record.agent, "state", AgentState.INITIALIZED)
        if not isinstance(state, AgentState):
            try:
                state = AgentState(str(state))
            except ValueError:
                state = AgentState.INITIALIZED
        return AgentMetadata(
            agent_id=record.agent_id,
            name=record.name,
            version=record.version,
            description=getattr(record.agent, "description", ""),
            architecture=getattr(record.agent, "architecture", "single"),
            capabilities=list(getattr(record.agent, "capabilities", []) or []),
            subscribed_events=list(record.subscribed_events),
            interval_seconds=getattr(record.agent, "interval_seconds", None),
            state=state,
            enabled=record.enabled,
            created_at=time.time(),
            updated_at=time.time(),
        )

    async def register(self, agent):
        await self.plane.add_agent(agent)
        return agent.agent_id

    async def unregister(self, agent_id):
        return await self.plane.remove_agent(agent_id)

    async def get_metadata(self, agent_id):
        record = self.plane.directory.get(agent_id)
        return self._metadata(record) if record is not None else None

    async def get_instance(self, agent_id):
        record = self.plane.directory.get(agent_id)
        return record.agent if record is not None else None

    async def list_agents(self, state=None):
        result = [self._metadata(record)
                  for record in self.plane.directory.records()]
        if state is not None:
            result = [item for item in result if item.state == state]
        return result

    async def update_state(self, agent_id, state):
        record = self.plane.directory.get(agent_id)
        if record is None:
            return False
        record.agent.state = state
        return True

    async def set_enabled(self, agent_id, enabled):
        return self.plane.set_enabled(agent_id, enabled)

    async def find_by_capability(self, capability_name):
        from vira.agent.orchestration.types import AgentMetadata
        return [self._metadata(record)
                for record in self.plane.directory.records()
                if any(getattr(cap, "name", cap) == capability_name
                       for cap in (record.capabilities or ()))]

    async def find_by_event(self, event_type):
        return [self._metadata(record)
                for record in self.plane.directory.snapshot.for_event(event_type)]

    async def get_status(self) -> dict:
        """Return detailed status of the agent service and its agents."""
        status = {
            "running": self._running,
            "agents": [],
            "scheduler": {
                "max_concurrent": 0,
                "running_tasks": 0,
                "pending_tasks": 0,
            },
            "runtime": {
                "memory_manager": "initialized" if self.runtime and self.runtime._memory else "not_available",
                "llm_manager": "initialized" if self.runtime and self.runtime._llm else "not_available",
            },
            "tools": {
                "total": 0,
                "names": [],
                "metadata": [],
                "mcp_connections": len(self._mcp_connections),
            }
        }

        if self.registry:
            agent_metas = await self.registry.list_agents()
            for meta in agent_metas:
                status["agents"].append({
                    "id": meta.agent_id,
                    "name": meta.name,
                    "version": meta.version,
                    "status": meta.state.value,
                    "architecture": meta.architecture,
                    "enabled": meta.enabled,
                    "capabilities": getattr(meta, 'capabilities', []),
                })

        if self.runtime_scheduler:
            metrics = self.runtime_scheduler.metrics()
            status["scheduler"]["max_concurrent"] = getattr(
                self.runtime_scheduler, "_max_concurrent", 0)
            status["scheduler"]["running_tasks"] = metrics["running"]
            status["scheduler"]["pending_tasks"] = metrics["queued"]

        status["proactive_scheduler"] = (
            self.proactive_scheduler.status() if self.proactive_scheduler
            else {"running": False}
        )

        if self.tool_registry:
            status["tools"]["total"] = len(self.tool_registry.list())
            status["tools"]["names"] = self.tool_registry.list()
            status["tools"]["metadata"] = self.tool_registry.metadata()

        return status