"""What can go wrong when talking to an Aris system."""


class ArisError(Exception):
    """Base of every error this library raises."""


class ArisConnectionError(ArisError):
    """The system could not be reached, or the connection dropped."""


class ArisUnsupportedError(ArisError):
    """Something answered, but not with an API v1 this library understands.

    Usually the system needs an update. The address may also belong to something
    other than Aris.
    """


class ArisAuthError(ArisError):
    """The API token is missing, wrong or deleted."""


class ArisApiError(ArisError):
    """The system refused a request.

    `code` is stable. `str(error)` is a sentence in English for people.
    """

    def __init__(
        self, status: int, code: str, message: str, issues: tuple[str, ...] = ()
    ) -> None:
        """Keep what the system said."""
        super().__init__(": ".join((message, *issues[:1])))
        self.status = status
        self.code = code
        self.message = message
        self.issues = issues


class ArisReadOnlyTokenError(ArisApiError):
    """The API token can read and not control."""


class ArisControlUnavailableError(ArisApiError):
    """Aris reads this equipment and does not control it."""
