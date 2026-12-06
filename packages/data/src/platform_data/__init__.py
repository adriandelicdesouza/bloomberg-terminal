"""Provider interfaces, provenance and adapters.

Public surface for this slice (issue #73):

- :mod:`platform_data.provider`: ``Provider``, ``Payload``, ``Observation``,
  ``ProviderError``, ``ErrorKind``, ``RateLimit``
- :mod:`platform_data.result`: ``Ok``, ``Err``, ``Result`` and helpers
- :mod:`platform_data.ratelimit`: ``RateLimiter``
- :mod:`platform_data.retry`: ``RetryPolicy``, ``call_with_retry``
- :mod:`platform_data.archive`: ``RawArchive``, ``Codec``, ``GzipCodec``
- :mod:`platform_data.interfaces`: domain ``Protocol`` classes

No concrete adapters live here yet.
"""

__version__ = "0.0.0"
