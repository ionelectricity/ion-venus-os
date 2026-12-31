"""The driver's configuration: the devices to publish on D-Bus, and how often to read them.

    [driver]
    relay_interval = 5
    hanblue_interval = 15

    [relay 1]
    name = Workshop
    address = 192.168.1.50
    passcode = 12345678
    position = input
    phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1
    loads = groups

    [hanblue 1]
    name = Main meter
    address = 192.168.1.60

N in [relay N] and [hanblue N] is part of the device's D-Bus service name, so a device keeps its service when others
are added or removed. Channels are named by id, channel1 to channel4, never numbered (ion-lan#7). The README describes
every option.
"""

from __future__ import annotations

import configparser
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from ion_lan import Channel, IdMapping

RELAY_MIN_INTERVAL = 3.0  # the relay refreshes its measurements every 3 seconds
HANBLUE_MIN_INTERVAL = 10.0  # the HANblue reads the meter at most every 10 seconds
CHANNELS = tuple(Channel)  # channel1 to channel4
POSITIONS = {"output": 0, "input": 1}  # as Venus OS writes /Position: 0 the AC output, 1 the AC input
LOADS = ("channels", "groups")  # an AC load for each channel, or one for each relay group


class ConfigError(ValueError):
    """The configuration can't be used. The message names the file, the section and the option."""


@dataclass(frozen=True)
class RelayConfig:
    index: int
    address: str
    position: int  # 0: the loads are on the Victron inverter's AC output; 1: on its AC input
    name: str | None = None
    port: int | None = None
    https: bool | None = None  # None: HTTPS, or plain HTTP when nothing answers on the HTTPS port
    passcode: str | None = None
    ca_cert: str | None = None  # file paths
    verify: bool = True
    client_cert: str | None = None
    client_key: str | None = None
    phases: Mapping[Channel, int] = IdMapping((channel, 1) for channel in CHANNELS)  # by channel: 1 to 3, L1 to L3
    channels: tuple[Channel, ...] = CHANNELS  # with loads = channels: the channels to publish
    loads: str = "channels"  # "channels": an AC load for each channel; "groups": one for each relay group

    def __post_init__(self) -> None:  # ids as given, as strings or members; a number raises ChannelError
        phases = IdMapping((Channel(channel), phase) for channel, phase in self.phases.items())
        if set(phases) != set(CHANNELS):
            raise ValueError(f"phases must give the phase of each of the four channels, not of {', '.join(phases)}")
        object.__setattr__(self, "phases", phases)
        object.__setattr__(self, "channels", tuple(Channel(channel) for channel in self.channels))


@dataclass(frozen=True)
class HANblueConfig:
    index: int
    address: str
    name: str | None = None
    port: int | None = None


@dataclass(frozen=True)
class Config:
    relays: tuple[RelayConfig, ...] = ()
    hanblues: tuple[HANblueConfig, ...] = ()
    relay_interval: float = 5.0
    hanblue_interval: float = 15.0


_SECTION = re.compile(r"(relay|hanblue) ([0-9]+)")
_INTERVALS = {"relay_interval": RELAY_MIN_INTERVAL, "hanblue_interval": HANBLUE_MIN_INTERVAL}
_RELAY_KEYS = {"name", "address", "port", "https", "passcode", "ca_cert", "verify", "client_cert", "client_key"}
_RELAY_KEYS |= {"position", "phases", "channels", "loads"}
_HANBLUE_KEYS = {"name", "address", "port"}
_HTTPS = {"auto": None, "on": True, "off": False}
_PHASES = {"l1": 1, "l2": 2, "l3": 3, "1": 1, "2": 2, "3": 3}
_LIST = re.compile(r"[\s,]+")  # the separators in a list of phases or channels
_PAIR = re.compile(r"\s*:\s*")  # between a channel and its phase, as in channel1:L1
_IDS = {channel.value: channel for channel in CHANNELS}  # "channel1": Channel.CHANNEL1
_NUMBERED = re.compile(r"(?:channel[\s_-]*)?([1-4])")  # 2, channel_2 or channel 2: a number where an id belongs


def load_config(path: str) -> Config:
    """Read the configuration file at `path`. Raises ConfigError, saying what is wrong and where."""
    parser = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=("#", ";"))
    try:
        with open(path, encoding="utf-8") as file:
            parser.read_file(file)
    except OSError as exc:
        raise ConfigError(f"Can't read {path}: {exc.strerror or exc}") from exc
    except (configparser.Error, UnicodeDecodeError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    if parser.defaults():
        raise ConfigError(f"{path}: a [DEFAULT] section isn't supported. Give each device its own options.")

    relays: list[RelayConfig] = []
    hanblues: list[HANblueConfig] = []
    intervals: dict[str, float] = {}
    for section in parser.sections():
        options = parser[section]
        where = f"{path}, [{section}]"
        if section == "driver":
            _check_keys(where, options, set(_INTERVALS))
            intervals = {key: _interval(where, key, options[key]) for key in options}
            continue
        match = _SECTION.fullmatch(section)
        if match is None:
            raise ConfigError(f"{where}: unknown section. Sections are [driver], [relay N] and [hanblue N].")
        kind, index = match.group(1), int(match.group(2))
        if not 1 <= index <= 65535:
            raise ConfigError(f"{where}: N must be from 1 to 65535.")
        known = relays if kind == "relay" else hanblues
        if any(device.index == index for device in known):
            raise ConfigError(f"{where}: another [{kind} N] section has the same N.")
        name = options.get("name", "").strip() or None
        if kind == "relay":
            _check_keys(where, options, _RELAY_KEYS)
            relays.append(_relay(where, options, index, name))
        else:
            _check_keys(where, options, _HANBLUE_KEYS)
            address = _required(where, options, "address")
            hanblues.append(HANblueConfig(index=index, address=address, name=name, port=_port(where, options)))
    if not relays and not hanblues:
        raise ConfigError(f"{path}: no [relay N] or [hanblue N] section, so there is nothing to publish.")
    return Config(
        relays=tuple(sorted(relays, key=lambda r: r.index)),
        hanblues=tuple(sorted(hanblues, key=lambda h: h.index)),
        **intervals,
    )


def _relay(where: str, options: configparser.SectionProxy, index: int, name: str | None) -> RelayConfig:
    address = _required(where, options, "address")
    https = options.get("https", "auto").strip().lower()
    if https not in _HTTPS:
        raise ConfigError(f"{where}: https must be auto, on or off, not {https!r}.")
    try:
        verify = options.getboolean("verify", fallback=True)
    except ValueError as exc:
        raise ConfigError(f"{where}: verify must be yes or no.") from exc
    loads = _loads(where, options)
    return RelayConfig(
        index=index, address=address, position=_position(where, options), name=name, port=_port(where, options),
        https=_HTTPS[https], passcode=options.get("passcode", "").strip() or None,
        ca_cert=_file(where, options, "ca_cert"), verify=verify, client_cert=_file(where, options, "client_cert"),
        client_key=_file(where, options, "client_key"), phases=_phases(where, options),
        channels=_channels(where, options), loads=loads,
    )


def _loads(where: str, options: configparser.SectionProxy) -> str:
    """What Venus OS shows: an AC load for each channel, or one for each relay group with all of its channels."""
    text = options.get("loads", "").strip().lower() or LOADS[0]
    if text not in LOADS:
        raise ConfigError(f"{where}: loads must be channels or groups, not {text!r}.")
    if text == "groups" and options.get("channels", "").strip():
        raise ConfigError(
            f"{where}: channels can't be combined with loads = groups, whose loads show every channel of their "
            "relay group. Leave channels out, or write loads = channels."
        )
    return text


def _position(where: str, options: configparser.SectionProxy) -> int:
    """Where the relay's loads are: the driver can't tell, so the option has no default."""
    text = options.get("position", "").strip().lower()
    if not text:
        raise ConfigError(
            f"{where}: position is missing. Write input when the relay's loads are on the AC input of the Victron "
            "inverter or charger, or output when they are on its AC output."
        )
    if text not in POSITIONS:
        raise ConfigError(f"{where}: position must be input or output, not {text!r}.")
    return POSITIONS[text]


def _phases(where: str, options: configparser.SectionProxy) -> IdMapping[Channel, int]:
    """The phase of each channel, by channel id: phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1."""
    text = options.get("phases", "").strip()
    if not text:
        return IdMapping((channel, 1) for channel in CHANNELS)
    words = _LIST.split(_PAIR.sub(":", text))
    pairs = [word.lower().partition(":") for word in words]
    found = {_IDS[channel]: _PHASES[phase] for channel, colon, phase in pairs
             if colon and channel in _IDS and phase in _PHASES}
    if len(found) == len(words) == len(CHANNELS):
        return IdMapping((channel, found[channel]) for channel in CHANNELS)
    if len(words) == len(CHANNELS) and all(word.lower() in _PHASES for word in words):  # 0.2's list, by position
        written = " ".join(f"{channel}:L{_PHASES[word.lower()]}" for channel, word in zip(CHANNELS, words))
        raise ConfigError(
            f"{where}: phases names each channel by its id now: write 'phases = {written}', not {text!r}."
        )
    raise ConfigError(
        f"{where}: phases must give the phase, L1, L2 or L3, of each of the four channels by id, such as "
        f"'phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1', not {text!r}."
    )


def _channels(where: str, options: configparser.SectionProxy) -> tuple[Channel, ...]:
    text = options.get("channels", "").strip()
    if not text:
        return CHANNELS
    words = [word.lower() for word in _LIST.split(text)]
    if all(word in _IDS for word in words) and len(set(words)) == len(words):
        return tuple(channel for channel in CHANNELS if channel.value in words)  # in id order
    numbered = [_NUMBERED.fullmatch(word) for word in words]
    if all(numbered) and len(set(words)) == len(words):
        written = " ".join(f"channel{match.group(1)}" for match in numbered if match)
        raise ConfigError(f"{where}: channels are named, not numbered: write 'channels = {written}', not {text!r}.")
    raise ConfigError(
        f"{where}: channels must list channel ids from channel1 to channel4, each once, such as "
        f"'channels = channel1 channel2', not {text!r}."
    )


def _check_keys(where: str, options: configparser.SectionProxy, allowed: set[str]) -> None:
    unknown = sorted(set(options) - allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown option {unknown[0]!r}. The options here are {', '.join(sorted(allowed))}.")


def _required(where: str, options: configparser.SectionProxy, key: str) -> str:
    value = options.get(key, "").strip()
    if not value:
        raise ConfigError(f"{where}: {key} is missing.")
    return value


def _port(where: str, options: configparser.SectionProxy) -> int | None:
    text = options.get("port", "").strip()
    if not text:
        return None
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise ConfigError(f"{where}: port must be a number from 1 to 65535, not {text!r}.")
    return int(text)


def _file(where: str, options: configparser.SectionProxy, key: str) -> str | None:
    path = options.get(key, "").strip()
    if not path:
        return None
    if not os.path.isfile(path):
        raise ConfigError(f"{where}: {key}: there is no file at {path}.")
    return path


def _interval(where: str, key: str, text: str) -> float:
    minimum = _INTERVALS[key]
    try:
        seconds = float(text)
    except ValueError as exc:
        raise ConfigError(f"{where}: {key} must be a number of seconds, not {text!r}.") from exc
    if not (math.isfinite(seconds) and seconds >= minimum):
        raise ConfigError(f"{where}: {key} must be at least {minimum:g} seconds.")
    return seconds
