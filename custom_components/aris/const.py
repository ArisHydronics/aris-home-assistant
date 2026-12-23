"""Constants for the Aris integration."""

from logging import Logger, getLogger
from typing import Final

DOMAIN: Final = "aris"
LOGGER: Final[Logger] = getLogger(__package__)

DEFAULT_HOST: Final = "aris.local"
DEFAULT_PORT: Final = 80
