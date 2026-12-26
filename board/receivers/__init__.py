"""RTL-SDR receivers: dongle enumeration, the preset catalogue, and the
supervisor that runs one decoder process per dongle (docs/BUILD-PLAN.md,
"Receivers are the user's choice")."""

__all__ = ["ReceiverManager"]


def __getattr__(name):
    # Imported lazily so `python -m board.receivers.devices` does not load
    # the manager first.
    if name == "ReceiverManager":
        from board.receivers.manager import ReceiverManager
        return ReceiverManager
    raise AttributeError(name)
