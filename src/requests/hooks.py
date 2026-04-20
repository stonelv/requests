"""
requests.hooks
~~~~~~~~~~~~~~

This module provides the capabilities for the Requests hooks system.

Available hooks:

``response``:
    The response generated from a Request.

``request_start``:
    Triggered before sending a request. Receives the PreparedRequest.

``request_end``:
    Triggered after a request completes (success or error). Receives a dict
    with 'response' or 'exception', and 'metrics' with request statistics.

``redirect``:
    Triggered when a redirect occurs. Receives a dict with 'response' (the
    redirect response), 'next_request' (the PreparedRequest for the next hop),
    and 'metrics' with current statistics.

``retry``:
    Triggered when a retry occurs. Receives a dict with 'exception' (the error
    that caused the retry), 'attempt' (the attempt number), 'metrics' with
    current statistics.

``error``:
    Triggered when a request fails with an exception. Receives the exception.
"""
HOOKS = ["response", "request_start", "request_end", "redirect", "retry", "error"]


def default_hooks():
    return {event: [] for event in HOOKS}


def dispatch_hook(key, hooks, hook_data, **kwargs):
    """Dispatches a hook dictionary on a given piece of data."""
    hooks = hooks or {}
    hooks = hooks.get(key)
    if hooks:
        if hasattr(hooks, "__call__"):
            hooks = [hooks]
        for hook in hooks:
            try:
                _hook_data = hook(hook_data, **kwargs)
                if _hook_data is not None:
                    hook_data = _hook_data
            except Exception:
                pass
    return hook_data
