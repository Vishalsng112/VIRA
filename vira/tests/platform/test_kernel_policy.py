"""Phase 3: kernel policy adapter, event authorization and lifecycle grants."""
import unittest

from vira.platform.events import (
    ContractRegistry,
    Event,
    EventBus,
    EventContract,
)
from vira.platform.events.dispatch import EventDenied
from vira.platform.kernel.policy import (
    AllowAllEventAuthorizer,
    KernelPolicy,
    KernelPolicyError,
)
from vira.platform.kernel.supervisor import ComponentSupervisor
from vira.security.policy import Principal
from vira.tests.platform.test_kernel_supervisor import Dummy


def policy_config(**overrides):
    config = {
        "default": "deny",
        "roles": {
            "system": {"grants": ["kernel.component.*", "event.publish.*",
                                  "event.subscribe.*"]},
            "user": {"grants": ["filesystem.read"]},
        },
        "policies": {
            "kernel": {
                "grants": ["kernel.component.*", "event.publish.*",
                           "event.subscribe.*"],
                "scope": ["kernel:*", "event:*"],
                "rules": [
                    {"id": "component",
                     "match": {"capability": "kernel.component.*"},
                     "effect": "allow"},
                    {"id": "publish",
                     "match": {"capability": "event.publish.*"},
                     "effect": "allow"},
                    {"id": "subscribe",
                     "match": {"capability": "event.subscribe.*"},
                     "effect": "allow"},
                ],
            },
        },
    }
    config.update(overrides)
    return config


class KernelPolicyTests(unittest.TestCase):
    def test_system_can_manage_components_user_cannot(self):
        policy = KernelPolicy(policy_config())
        policy.require_component("start", "core.events")
        with self.assertRaises(KernelPolicyError):
            policy.require_component(
                "start", "core.events", Principal(roles=("user",)))

    def test_event_publish_is_scoped_to_actor_roles(self):
        policy = KernelPolicy(policy_config())
        event = Event("device.battery", actor_roles=("system",))
        self.assertTrue(policy.authorize_publish(event).allowed)
        denied = Event("device.battery", actor_roles=("user",))
        self.assertTrue(policy.authorize_publish(denied).denied)

    def test_event_subscription_allowed_for_system(self):
        policy = KernelPolicy(policy_config())
        self.assertTrue(policy.authorize_subscribe("device.battery", "core").allowed)

    def test_event_denied_without_grant(self):
        config = policy_config()
        config["roles"]["system"]["grants"] = ["kernel.component.*"]
        policy = KernelPolicy(config)
        self.assertTrue(policy.authorize_publish(Event("device.battery")).denied)


class EventPlanePolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_bus_is_fail_closed(self):
        registry = ContractRegistry()
        registry.register(EventContract("test.event"))
        bus = EventBus(contracts=registry)
        await bus.start()
        try:
            with self.assertRaises(EventDenied):
                bus.subscribe("test.event", lambda event: None)
            with self.assertRaises(EventDenied):
                await bus.publish(Event("test.event"))
        finally:
            await bus.stop()

    async def test_policy_allows_publish_and_subscribe(self):
        registry = ContractRegistry()
        registry.register(EventContract("test.event"))
        bus = EventBus(contracts=registry, authorizer=KernelPolicy(policy_config()))
        await bus.start()
        seen = []

        async def handler(event):
            seen.append(event.type)

        bus.subscribe("test.event", handler)
        self.assertEqual(await bus.publish(Event("test.event")), 1)
        await bus.drain()
        self.assertEqual(seen, ["test.event"])
        await bus.stop()

    async def test_policy_denies_unknown_event(self):
        registry = ContractRegistry()
        registry.register(EventContract("allowed.event"))
        config = policy_config()
        config["roles"]["system"]["grants"] = ["event.publish.allowed.*"]
        config["policies"]["kernel"]["grants"] = ["event.publish.allowed.*"]
        config["policies"]["kernel"]["rules"] = [
            {"id": "publish", "match": {"capability": "event.publish.allowed.*"},
             "effect": "allow"}]
        bus = EventBus(contracts=registry, authorizer=KernelPolicy(config))
        await bus.start()
        try:
            with self.assertRaises(EventDenied):
                await bus.publish(Event("other.event"))
        finally:
            await bus.stop()


class SupervisorPolicyTests(unittest.IsolatedAsyncioTestCase):
    def test_load_requires_policy(self):
        policy = KernelPolicy(policy_config())
        supervisor = ComponentSupervisor(
            policy=policy, principal=Principal(roles=("user",)))
        with self.assertRaises(KernelPolicyError):
            supervisor.register(Dummy("a"))

    async def test_denied_start_rolls_back_nothing(self):
        policy = KernelPolicy(policy_config())
        supervisor = ComponentSupervisor(
            policy=policy, principal=Principal(roles=("system",)))
        supervisor.register(Dummy("a"))
        # A policy that denies start but allows load.
        config = policy_config()
        config["roles"]["system"]["grants"] = ["kernel.component.load"]
        config["policies"]["kernel"]["grants"] = ["kernel.component.load"]
        config["policies"]["kernel"]["rules"] = [
            {"id": "load", "match": {"capability": "kernel.component.load"},
             "effect": "allow"}]
        denied = KernelPolicy(config)
        supervisor = ComponentSupervisor(
            policy=denied, principal=Principal(roles=("system",)))
        supervisor.register(Dummy("a"))
        with self.assertRaises(Exception) as caught:
            await supervisor.start_all()
        self.assertIn("kernel.component.start", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
