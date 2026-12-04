# Plugin SDK

VIRA Server loads plugins from a Python entrypoint that is registered through
the API or the console. A plugin receives a scoped context, registers tools and
routes, and is unloaded when disabled.

## Register a plugin

```http
POST /api/v1/plugins
{
  "name": "hello-world",
  "version": "1.0.0",
  "entrypoint": "my_plugin:HelloWorld",
  "permissions": ["tools.register", "routes.register"]
}
```

`entrypoint` uses `module:object` notation. The module must be importable by the
server process. The object may be a class or an instance. If it is a class, the
server instantiates it.

The plugin object provides `setup(context)` or `register(context)`. `setup` may
be async.

## Permissions

| Permission | Allows |
|---|---|
| `tools.register` | `context.register_tool(tool)` |
| `routes.register` | `context.register_router(router)` |
| `sensors.register` | `context.register_sensor(name, sensor)` |
| `agents.register` | `context.register_agent(name, agent)` |

Registering without the matching permission raises `ForbiddenError`.

## Tools

Tools use the Pydantic-first contract from `vira_server.tools`:

```python
from pydantic import Field

from vira_server.core.contracts import StrictModel
from vira_server.tools import ToolContext, ToolMetadata
from vira_server.tools.tool import BaseTool


class WordCountInput(StrictModel):
    text: str = Field(min_length=0, max_length=20000)


class WordCountOutput(StrictModel):
    text: str


class WordCountTool(BaseTool):
    metadata = ToolMetadata(
        name="example.word_count",
        title="Count words",
        description="Count words and characters in a short piece of text.",
        when_to_use="Use for deterministic word or character counts.",
        actions=("read",),
    )
    input_model = WordCountInput
    output_model = WordCountOutput

    async def execute(self, value: WordCountInput,
                      context: ToolContext) -> WordCountOutput:
        words = value.text.split()
        return WordCountOutput(
            text=f"words={len(words)} characters={len(value.text)}")
```

The fully qualified `metadata.name` is the tool name exposed to agents and the
API. Every tool declares an input model and an output model.

## Routes

```python
from fastapi import APIRouter


class HelloWorld:
    async def setup(self, context):
        context.register_tool(WordCountTool())

        router = APIRouter()

        @router.get("/hello")
        async def hello():
            return {"message": "Hello", "plugin": context.plugin.name}

        context.register_router(router)
```

Routers are mounted when the plugin activates. Prefix them with
`/api/v1/ext/<plugin>` to avoid collisions.

## Lifecycle

- register: store the plugin record and permissions;
- enable: import the entrypoint, create the context and call `setup`;
- disable: unregister tools, remove routes and call `shutdown` if present;
- errors are recorded on the plugin record as `status=error` and `last_error`.

The console Integrations page lists plugins, their status, permissions and
registrations, and provides enable, disable and test actions.
