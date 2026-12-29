"""Token use of each finished model call, for the bar. PROTOCOL.md: spent."""

from contextlib import suppress

report = None  # The worker sets it to a callable.


def spent(model, input, cached, output, seconds, first):
    """input includes cached. first: seconds until the first token, or None."""
    if report:
        with suppress(Exception):  # Counting must never break a reply.
            report(dict(model=model, input=input, cached=cached, output=output, seconds=seconds, first=first))
