class NCGError(Exception):
    """Base for domain errors that map to a 4xx rather than a 500."""


class OutOfScope(NCGError):
    """The actor's scope node is not an ancestor of the target node."""


class DelegationDenied(NCGError):
    """The actor may only create roles strictly below their own."""


class NonceRejected(NCGError):
    """A capture upload did not echo a live nonce for this request."""


class EdgeWriteRefused(NCGError):
    """An edge process attempted an authorisation decision or a scope write."""
