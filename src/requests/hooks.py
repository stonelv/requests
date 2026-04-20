"""
requests.hooks
~~~~~~~~~~~~~~

This module provides the capabilities for the Requests hooks system.

Available hooks:

``response``:
    The response generated from a Request.

``request_start``:
    Triggered before sending a request. Receives the PreparedRequest and
    a 'metrics' keyword argument with RequestMetrics.

``request_end``:
    Triggered after a request completes (success or error). Receives a dict
    with 'response' or 'exception', and 'metrics' with request statistics.

``redirect``:
    Triggered when a redirect occurs. Receives a dict with 'response' (the
    redirect response), 'next_request' (the PreparedRequest for the next hop),
    and 'metrics' with current statistics.

``retry``:
    Triggered when retries are exhausted. Receives a dict with 'exception'
    (the MaxRetryError/RetryError), 'retry_count' (the number of retries),
    and 'metrics' with current statistics.

``error``:
    Triggered when a request fails with an exception. Receives the exception
    and a 'metrics' keyword argument with RequestMetrics.

Note:
    - The ``response`` hook maintains backward compatibility: exceptions will
      propagate and may affect the request flow.
    - New observability hooks (``request_start``, ``request_end``, ``redirect``,
      ``retry``, ``error``) are isolated: exceptions are caught and logged
      as warnings to prevent breaking the request flow.
"""
import logging
import warnings

HOOKS = ["response", "request_start", "request_end", "redirect", "retry", "error"]

OBSERVABILITY_HOOKS = {"request_start", "request_end", "redirect", "retry", "error"}

logger = logging.getLogger(__name__)


def default_hooks():
    return {event: [] for event in HOOKS}


def dispatch_hook(key, hooks, hook_data, **kwargs):
    """Dispatches a hook dictionary on a given piece of data.
    
    Behavior:
    - For ``response`` hook: Maintains backward compatibility. Exceptions from
      hooks will propagate (same as original behavior).
    - For observability hooks (``request_start``, ``request_end``, ``redirect``,
      ``retry``, ``error``): Isolated execution. Exceptions are caught and
      logged as warnings to prevent breaking the request flow.
    
    :param key: The hook name (e.g., 'response', 'request_start').
    :param hooks: Dictionary of hooks.
    :param hook_data: Data to pass to the hooks.
    :param kwargs: Additional keyword arguments to pass to the hooks.
    :return: The potentially modified hook_data.
    """
    hooks = hooks or {}
    hooks = hooks.get(key)
    if hooks:
        if hasattr(hooks, "__call__"):
            hooks = [hooks]
        
        is_observability_hook = key in OBSERVABILITY_HOOKS
        
        for hook in hooks:
            if is_observability_hook:
                try:
                    _hook_data = hook(hook_data, **kwargs)
                    if _hook_data is not None:
                        hook_data = _hook_data
                except Exception as e:
                    msg = f"Observability hook '{key}' raised an exception: {e}"
                    warnings.warn(msg, category=RequestWarning, stacklevel=3)
                    logger.warning(msg, exc_info=True)
            else:
                _hook_data = hook(hook_data, **kwargs)
                if _hook_data is not None:
                    hook_data = _hook_data
    return hook_data


class RequestWarning(Warning):
    """Warning category for request-related issues.
    
    Used when observability hooks raise exceptions.
    """
    pass
