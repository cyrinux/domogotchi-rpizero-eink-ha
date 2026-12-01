"""TLS transport configuration and experimental INA219 battery tests."""

from __future__ import annotations

import subprocess
import sys
import types

import pytest

from domogotchi.config.loader import load_config_from_dict
from domogotchi.config.model import ConfigError
from domogotchi.hardware.battery import Ina219Battery
from domogotchi.mqtt.topics import Topics
from domogotchi.mqtt.transport import MqttTransport


def _make_cert(tmp_path):
    cert = tmp_path / "cert.pem"
    key = tmp_path / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-subj",
            "/CN=localhost",
            "-keyout",
            str(key),
            "-out",
            str(cert),
            "-days",
            "1",
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return cert, key


def test_tls_client_certificate_configuration(tmp_path):
    cert, key = _make_cert(tmp_path)
    config = load_config_from_dict(
        {
            "mqtt": {
                "host": "localhost",
                "tls": {
                    "enabled": True,
                    "ca_cert": str(cert),
                    "certfile": str(cert),
                    "keyfile": str(key),
                },
            }
        },
        base_dir=tmp_path,
    )
    transport = MqttTransport(config, Topics.from_config(config))
    assert transport.client._ssl_context is not None
    assert transport.client._ssl_context.verify_mode is not None
    assert transport.client._will_topic == b"domogotchi/home/availability"


def test_tls_insecure_and_missing_pair_validation(tmp_path):
    cert, key = _make_cert(tmp_path)
    config = load_config_from_dict(
        {
            "mqtt": {
                "tls": {
                    "enabled": True,
                    "ca_cert": str(cert),
                    "insecure": True,
                }
            }
        },
        base_dir=tmp_path,
    )
    transport = MqttTransport(config, Topics.from_config(config))
    assert transport.client._ssl_context.check_hostname is False
    import ssl

    assert transport.client._ssl_context.verify_mode == ssl.CERT_NONE
    with pytest.raises(ConfigError, match="together"):
        load_config_from_dict(
            {"mqtt": {"tls": {"enabled": True, "certfile": str(cert)}}}, base_dir=tmp_path
        )
    with pytest.raises(ConfigError, match="file not found"):
        load_config_from_dict(
            {
                "mqtt": {
                    "tls": {
                        "enabled": True,
                        "certfile": str(cert),
                        "keyfile": str(key),
                        "ca_cert": str(tmp_path / "missing.pem"),
                    }
                }
            },
            base_dir=tmp_path,
        )


def test_ina219_provider_reads_voltage_and_charging(monkeypatch):
    bus_voltage = 3.8
    shunt_voltage = 0.002  # 20 mA across 0.1 ohm
    bus_raw = int(bus_voltage / 0.004) << 3
    shunt_raw = int(shunt_voltage / 0.00001) & 0xFFFF

    class FakeSMBus:
        def __init__(self, bus):
            self.bus = bus

        def write_i2c_block_data(self, address, register, data):
            assert len(data) == 2

        def read_i2c_block_data(self, address, register, length):
            if register == 0x02:
                value = bus_raw
            elif register == 0x01:
                value = shunt_raw
            else:
                value = 0
            return [(value >> 8) & 0xFF, value & 0xFF][:length]

    fake_module = types.ModuleType("smbus2")
    fake_module.SMBus = FakeSMBus
    monkeypatch.setitem(sys.modules, "smbus2", fake_module)
    config = load_config_from_dict(
        {
            "battery": {
                "provider": "ina219",
                "ina219": {
                    "bus": 1,
                    "address": 0x43,
                    "shunt_ohms": 0.1,
                    "max_voltage": 4.2,
                    "min_voltage": 3.0,
                },
            }
        },
        base_dir="/tmp",
    )
    status = Ina219Battery(config.battery).read()
    assert status is not None
    assert status.voltage == pytest.approx(3.8, abs=0.02)
    assert status.percent == 66
    assert status.charging is True
    assert status.source == "ina219"


def test_ina219_missing_smbus_returns_none(monkeypatch):
    monkeypatch.setitem(sys.modules, "smbus2", None)
    config = load_config_from_dict({"battery": {"provider": "ina219"}}, base_dir="/tmp")
    assert Ina219Battery(config.battery).read() is None
