"""Observable-event notification routing (thin facade)."""

from .phase6 import (
    NotificationRouter, NotificationRule, NotificationRuleStore,
    RoutingContext, RoutingDecision,
)

__all__ = [
    "NotificationRouter", "NotificationRule", "NotificationRuleStore",
    "RoutingContext", "RoutingDecision",
]
