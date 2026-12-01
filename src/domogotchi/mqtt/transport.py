"""Paho MQTT transport with TLS, LWT, reconnection and MQTTv5 retain handling."""

from __future__ import annotations

import logging
import ssl
import threading
from typing import Callable, Optional

import paho.mqtt.client as mqtt

from domogotchi.config.model import Config
from domogotchi.mqtt.topics import Topics

LOG = logging.getLogger(__name__)
OFFLINE = "offline"
ONLINE = "online"


class MqttTransport:
    def __init__(
        self,
        config: Config,
        topics: Topics,
        *,
        message_callback: Optional[Callable[[str, bytes, bool], None]] = None,
        connection_callback: Optional[Callable[[bool], None]] = None,
    ):
        self.config = config
        self.topics = topics
        self.message_callback = message_callback
        self.connection_callback = connection_callback
        self._connected = False
        self._stopping = False
        self._lock = threading.Lock()
        protocol = mqtt.MQTTv5 if config.mqtt.protocol == "5" else mqtt.MQTTv311
        client_id = config.mqtt.client_id or f"domogotchi-{config.device.id}"
        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=protocol,
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.reconnect_delay_set(
            min_delay=int(max(1, config.mqtt.reconnect_min)),
            max_delay=int(max(1, config.mqtt.reconnect_max)),
        )
        self.client.connect_timeout = float(config.mqtt.connect_timeout)
        self.client.enable_logger(LOG)
        if config.mqtt.username is not None:
            self.client.username_pw_set(config.mqtt.username, config.mqtt.password)
        elif config.mqtt.password is not None:
            self.client.username_pw_set("domogotchi", config.mqtt.password)
        if config.mqtt.tls.enabled:
            self._configure_tls()
        self.client.will_set(
            topics.availability,
            OFFLINE,
            qos=config.mqtt.qos,
            retain=True,
        )

    def _configure_tls(self) -> None:
        tls = self.config.mqtt.tls
        context = ssl.create_default_context(cafile=tls.ca_cert)
        if tls.certfile and tls.keyfile:
            context.load_cert_chain(certfile=tls.certfile, keyfile=tls.keyfile)
        if tls.insecure:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        self.client.tls_set_context(context)

    @property
    def connected(self) -> bool:
        return self._connected

    def start(self) -> None:
        if not self.config.mqtt.enabled:
            LOG.info("MQTT is disabled by configuration")
            return
        self._stopping = False
        try:
            self.client.connect_async(
                self.config.mqtt.host,
                self.config.mqtt.port,
                keepalive=self.config.mqtt.keepalive,
            )
            self.client.loop_start()
            LOG.info(
                "connecting to MQTT broker %s:%s (client_id=%s, protocol=%s)",
                self.config.mqtt.host,
                self.config.mqtt.port,
                self.client._client_id.decode()
                if isinstance(self.client._client_id, bytes)
                else self.client._client_id,
                self.config.mqtt.protocol,
            )
        except (OSError, ValueError) as exc:
            LOG.error("cannot start MQTT connection: %s", exc)

    def stop(self) -> None:
        self._stopping = True
        if self._connected:
            try:
                self.client.publish(
                    self.topics.availability, OFFLINE, qos=self.config.mqtt.qos, retain=True
                )
            except (RuntimeError, OSError, ValueError) as exc:
                LOG.debug("could not publish offline availability: %s", exc)
        try:
            self.client.disconnect()
        except (RuntimeError, OSError) as exc:
            LOG.debug("MQTT disconnect error: %s", exc)
        self.client.loop_stop()
        self._set_connected(False)

    def publish(
        self, topic: str, payload: str, *, retain: bool = False, qos: Optional[int] = None
    ) -> bool:
        if not self._connected:
            LOG.debug("not publishing %s while MQTT is disconnected", topic)
            return False
        try:
            info = self.client.publish(
                topic, payload, qos=self.config.mqtt.qos if qos is None else qos, retain=retain
            )
            return info.rc == mqtt.MQTT_ERR_SUCCESS
        except (RuntimeError, OSError, ValueError) as exc:
            LOG.warning("MQTT publish to %s failed: %s", topic, exc)
            return False

    def disconnect_for_simulation(self) -> None:
        """Used by the simulator to demonstrate offline recovery."""
        try:
            self.client.disconnect()
        except (RuntimeError, OSError) as exc:
            LOG.debug("simulated disconnect error: %s", exc)
        self._set_connected(False)

    def reconnect_after_simulation(self) -> None:
        if not self.config.mqtt.enabled:
            return
        try:
            self.client.connect_async(
                self.config.mqtt.host,
                self.config.mqtt.port,
                keepalive=self.config.mqtt.keepalive,
            )
            self.client.loop_start()
        except (OSError, ValueError) as exc:
            LOG.error("cannot reconnect to MQTT: %s", exc)

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            LOG.error("MQTT connection refused: %s", reason_code)
            self._set_connected(False)
            return
        LOG.info("connected to MQTT broker")
        self._set_connected(True)
        command_topics = [(topic, self.config.mqtt.qos) for topic in self.topics.command_topics]
        if self.config.mqtt.protocol == "5":
            options = mqtt.SubscribeOptions(
                qos=self.config.mqtt.qos,
                noLocal=False,
                retainAsPublished=False,
                retainHandling=2,  # MQTT retainHandling 2: do not send retained messages
            )
            for topic in self.topics.command_topics:
                client.subscribe(topic, options=options)
        else:
            for topic, qos in command_topics:
                client.subscribe(topic, qos=qos)
        if self.config.home_state_topic:
            client.subscribe(self.config.home_state_topic, qos=self.config.mqtt.qos)
        if self.config.mqtt.ha_status_topic:
            client.subscribe(self.config.mqtt.ha_status_topic, qos=self.config.mqtt.qos)
        client.publish(self.topics.availability, ONLINE, qos=self.config.mqtt.qos, retain=True)
        if self.connection_callback is not None:
            self.connection_callback(True)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        LOG.warning("MQTT disconnected: %s", reason_code)
        self._set_connected(False)
        if self.connection_callback is not None and not self._stopping:
            self.connection_callback(False)

    def _on_message(self, client, userdata, message) -> None:
        topic = message.topic
        payload = message.payload or b""
        retain = bool(message.retain)
        LOG.debug("MQTT message on %s (retain=%s, %d bytes)", topic, retain, len(payload))
        if self.message_callback is not None:
            try:
                self.message_callback(topic, payload, retain)
            except Exception:  # pragma: no cover - defensive boundary
                LOG.exception("unhandled error in MQTT message callback")

    def _set_connected(self, value: bool) -> None:
        with self._lock:
            self._connected = value
