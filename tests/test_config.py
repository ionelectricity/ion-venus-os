"""The configuration file."""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from ion_lan import Channel, ChannelError

from ion_venus_os.config import Config, ConfigError, HANblueConfig, RelayConfig, load_config

RELAY = "[relay 1]\naddress = a\nposition = input\n"
PHASES = {"channel1": 1, "channel2": 2, "channel3": 3, "channel4": 1}


def write(tmp_path: Path, text: str) -> str:
    path = tmp_path / "config.ini"
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return str(path)


def test_a_full_configuration(tmp_path: Path) -> None:
    ca = tmp_path / "ca.pem"
    ca.write_text("-----BEGIN CERTIFICATE-----\n", encoding="utf-8")
    path = write(tmp_path, f"""
        [driver]
        relay_interval = 10   # a comment

        [relay 2]
        name = Plant room
        address = 192.168.1.51
        port = 8443
        https = on
        passcode = 12345678
        ca_cert = {ca}
        verify = no
        position = Output
        phases = channel1:L1, Channel2: l2, channel3 : 3 channel4:L1
        channels = channel4 Channel1

        [relay 1]
        address = 192.168.1.50
        position = input

        [relay 3]
        address = 192.168.1.52
        position = output
        phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1
        loads = Groups

        [hanblue 1]
        name = Main meter
        address = 192.168.1.60
        """)
    assert load_config(path) == Config(
        relays=(
            RelayConfig(index=1, address="192.168.1.50", position=1),  # in index order, with the defaults
            RelayConfig(index=2, address="192.168.1.51", position=0, name="Plant room", port=8443, https=True,
                        passcode="12345678", ca_cert=str(ca), verify=False, phases=PHASES,
                        channels=("channel1", "channel4")),  # in id order
            RelayConfig(index=3, address="192.168.1.52", position=0, phases=PHASES, loads="groups"),
        ),
        hanblues=(HANblueConfig(index=1, address="192.168.1.60", name="Main meter"),),
        relay_interval=10.0,
        hanblue_interval=15.0,  # the default
    )
    relay = load_config(path).relays[1]
    assert relay.channels == (Channel.CHANNEL1, Channel.CHANNEL4) and list(relay.phases) == list(Channel)  # members
    assert dict(load_config(path).relays[0].phases) == dict.fromkeys(Channel, 1)  # all on L1 by default


def test_https(tmp_path: Path) -> None:
    for text, https in (("auto", None), ("on", True), ("off", False), ("OFF", False)):
        assert load_config(write(tmp_path, f"{RELAY}https = {text}\n")).relays[0].https is https


def test_loads(tmp_path: Path) -> None:
    """An AC load for each channel by default, as before relay groups; channels only go with that."""
    assert load_config(write(tmp_path, RELAY)).relays[0].loads == "channels"
    relay = load_config(write(tmp_path, f"{RELAY}loads = channels\nchannels = channel2,channel3\n")).relays[0]
    assert (relay.loads, relay.channels) == ("channels", ("channel2", "channel3"))
    relay = load_config(write(tmp_path, f"{RELAY}loads = groups\nchannels =\n")).relays[0]  # an empty channels
    assert (relay.loads, relay.channels) == ("groups", tuple(Channel))


def test_the_settings_name_channels_by_id() -> None:
    """The configuration's own objects take ids too, never numbers (ion-lan#7)."""
    relay = RelayConfig(index=1, address="a", position=1, channels=("channel2",), phases=PHASES)
    assert relay.channels == (Channel.CHANNEL2,) and relay.phases[Channel.CHANNEL3] == 3
    with pytest.raises(ChannelError, match="named, not numbered"):
        RelayConfig(index=1, address="a", position=1, channels=(2,))
    with pytest.raises(ChannelError):
        RelayConfig(index=1, address="a", position=1, phases={1: 1, 2: 1, 3: 1, 4: 1})
    with pytest.raises(ValueError, match="it lacks channel2, channel3, channel4"):
        RelayConfig(index=1, address="a", position=1, phases={"channel1": 1})
    with pytest.raises(TypeError, match="phases must be a mapping keyed by channel id"):
        RelayConfig(index=1, address="a", position=1, phases=(1, 2, 3, 1))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[relay 1]\nposition = input\n", "[relay 1]: address is missing"),
        ("[relay 1]\naddress = a\n", "position is missing. Write input"),
        ("[relay 1]\naddress = a\nposition = inside\n", "position must be input or output, not 'inside'"),
        (f"{RELAY}phases = L1 L2 L3\n", "phases must give the phase, L1, L2 or L3, of each of the four channels by id"),
        (f"{RELAY}phases = L1 L2 L3 L4\n", "phases must give the phase, L1, L2 or L3, of each of the four channels"),
        (f"{RELAY}phases = l1 2 L3 L1\n",  # 0.2's list, by position
         "phases names each channel by its id now: write 'phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1', "
         "not 'l1 2 L3 L1'"),
        (f"{RELAY}phases = channel1:L1 channel2:L2 channel3:L3\n", "of each of the four channels by id"),
        (f"{RELAY}phases = channel1:L1 channel1:L2 channel3:L3 channel4:L1\n", "of each of the four channels by id"),
        (f"{RELAY}phases = channel1:L4 channel2:L2 channel3:L3 channel4:L1\n", "of each of the four channels by id"),
        (f"{RELAY}phases = channel5:L1 channel2:L2 channel3:L3 channel4:L1\n", "of each of the four channels by id"),
        (f"{RELAY}phases = channel1=L1 channel2=L2 channel3=L3 channel4=L1\n", "such as 'phases = channel1:L1"),
        (f"{RELAY}channels = 1 2\n", "channels are named, not numbered: write 'channels = channel1 channel2', not '1"),
        (f"{RELAY}channels = channel_3\n", "channels are named, not numbered: write 'channels = channel3'"),
        (f"{RELAY}channels = channel2 1\n", "channels are named, not numbered: write 'channels = channel2 channel1'"),
        (f"{RELAY}channels = 2 channel2\n", "channels must list channel ids from channel1 to channel4, each"),
        (f"{RELAY}channels = channel_1 channel-1\n", "channels must list channel ids from channel1 to channel4, each"),
        (f"{RELAY}phases = 1:L1 2:L2 channel3:L3 channel_4:L1\n",
         "channels are named, not numbered: write 'phases = channel1:L1 channel2:L2 channel3:L3 channel4:L1', not"),
        (f"{RELAY}phases = 1:L1 1:L2 channel3:L3 channel4:L1\n", "of each of the four channels by id"),
        (f"{RELAY}channels = 1 5\n", "channels must list channel ids from channel1 to channel4, each once"),
        (f"{RELAY}channels = 2 2\n", "channels must list channel ids from channel1 to channel4, each once"),
        (f"{RELAY}channels = channel1 Channel1\n", "channels must list channel ids from channel1 to channel4, each"),
        (f"{RELAY}channels = channel5\n", "channels must list channel ids from channel1 to channel4, each once"),
        (f"{RELAY}channels = ,channel1\n", "channels must list channel ids from channel1 to channel4, each once"),
        (f"{RELAY}loads = phases\n", "loads must be channels or groups, not 'phases'"),
        (f"{RELAY}loads = groups\nchannels = channel1\n", "[relay 1]: channels can't be combined with loads = groups"),
        ("[relay 0]\naddress = a\nposition = input\n", "N must be from 1 to 65535"),
        ("[relay 70000]\naddress = a\nposition = input\n", "N must be from 1 to 65535"),
        (f"{RELAY}[relay 01]\naddress = b\nposition = input\n", "[relay 01]: another [relay N] section has the same N"),
        ("[relays 1]\naddress = a\n", "unknown section. Sections are [driver], [relay N] and [hanblue N]"),
        (f"{RELAY}adress = b\n", "unknown option 'adress'"),
        ("[hanblue 1]\naddress = a\nposition = input\n", "unknown option 'position'"),
        (f"{RELAY}https = maybe\n", "https must be auto, on or off"),
        (f"{RELAY}port = 70000\n", "port must be a number from 1 to 65535"),
        (f"{RELAY}port = http\n", "port must be a number from 1 to 65535"),
        (f"{RELAY}verify = sometimes\n", "verify must be yes or no"),
        (f"{RELAY}ca_cert = /nonexistent/ca.pem\n", "ca_cert: there is no file at"),
        (f"[driver]\nrelay_interval = 1\n{RELAY}", "relay_interval must be at least 3 seconds"),
        (f"[driver]\nhanblue_interval = inf\n{RELAY}", "hanblue_interval must be at least 10 seconds"),
        (f"[driver]\nrelay_interval = soon\n{RELAY}", "relay_interval must be a number of seconds"),
        (f"[driver]\nevents_interval = 5\n{RELAY}", "unknown option 'events_interval'"),
        ("[driver]\n", "there is nothing to publish"),
        (f"[DEFAULT]\nport = 80\n{RELAY}", "a [DEFAULT] section isn't supported"),
        ("address = a\n", "File contains no section headers"),
        (f"{RELAY}address = b\n", "option 'address' in section 'relay 1' already exists"),
    ],
)
def test_errors(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ConfigError) as error:
        load_config(write(tmp_path, text))
    assert message in str(error.value)
    assert "config.ini" in str(error.value)  # it names the file


def test_a_file_that_isnt_there(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Can't read .*missing.ini: No such file or directory"):
        load_config(str(tmp_path / "missing.ini"))
