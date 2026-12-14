"""Observable-event notification routing (thin facade)."""

from .phase6 import (
    DEFAULT_ROUTING_RULE, NotificationRouter, NotificationRule,
    NotificationRuleStore, RoutingContext, RoutingDecision,
)

__all__ = [
    "DEFAULT_ROUTING_RULE", "NotificationRouter", "NotificationRule",
    "NotificationRuleStore", "RoutingContext", "RoutingDecision",
]
