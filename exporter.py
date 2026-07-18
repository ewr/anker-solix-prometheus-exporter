#!/usr/bin/env python3
"""Anker F3800 Prometheus Exporter using MQTT for real-time metrics."""

import asyncio
import logging
import os
import signal
import sys

from aiohttp import ClientSession
from prometheus_client import Gauge, start_http_server

# Configure logging
logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

# Prometheus metrics
METRICS = {
    "temperature": Gauge(
        "anker_temperature_celsius",
        "Device temperature in Celsius",
        ["device_sn", "device_name"],
    ),
    "ac_input_power": Gauge(
        "anker_ac_input_power_watts",
        "AC charging power in watts",
        ["device_sn", "device_name"],
    ),
    "dc_input_power": Gauge(
        "anker_dc_input_power_watts",
        "Solar/DC input power in watts",
        ["device_sn", "device_name"],
    ),
    "ac_output_power": Gauge(
        "anker_ac_output_power_watts",
        "AC output power in watts",
        ["device_sn", "device_name"],
    ),
    "dc_output_power": Gauge(
        "anker_dc_output_power_watts",
        "DC output power in watts",
        ["device_sn", "device_name"],
    ),
    "battery_soc": Gauge(
        "anker_battery_soc_percent",
        "Battery state of charge (0-100%)",
        ["device_sn", "device_name"],
    ),
    "battery_soh": Gauge(
        "anker_battery_soh_percent",
        "Battery state of health",
        ["device_sn", "device_name"],
    ),
    "battery_charge": Gauge(
        "anker_battery_charge_watts",
        "Power charging into battery in watts",
        ["device_sn", "device_name"],
    ),
    "battery_discharge": Gauge(
        "anker_battery_discharge_watts",
        "Power discharging from battery in watts",
        ["device_sn", "device_name"],
    ),
    "charged_energy": Gauge(
        "anker_charged_energy_wh",
        "Total energy charged in watt-hours",
        ["device_sn", "device_name"],
    ),
    "discharged_energy": Gauge(
        "anker_discharged_energy_wh",
        "Total energy discharged in watt-hours",
        ["device_sn", "device_name"],
    ),
}

# Store device names for use in callbacks
device_names: dict[str, str] = {}


def update_metrics(device_sn: str, device_name: str, data: dict) -> None:
    """Update Prometheus metrics from device data."""
    labels = {"device_sn": device_sn, "device_name": device_name}

    # Map source fields to metric names
    # These field names come from the anker-solix-api MQTT data
    field_mapping = {
        # Temperature
        "temperature": "temperature",
        # AC power
        "ac_input_power": "ac_input_power",
        "ac_output_power": "ac_output_power",
        # DC/Solar power
        "dc_input_power": "dc_input_power",
        "photovoltaic_power": "dc_input_power",  # MQTT field name for solar
        # DC output (sum of USB-C, USB-A, 12V outputs if needed)
        "dc_output_power": "dc_output_power",
        "dc_output_power_total": "dc_output_power",
        # Battery SOC
        "battery_soc": "battery_soc",
        "main_battery_soc": "battery_soc",  # MQTT field name
        "soc": "battery_soc",
        # Battery SOH
        "battery_soh": "battery_soh",
        # Charge/discharge power
        "bat_charge_power": "battery_charge",
        "bat_discharge_power": "battery_discharge",
        "charging_power": "battery_charge",
        # Energy totals
        "charged_energy": "charged_energy",
        "discharged_energy": "discharged_energy",
    }

    for source_field, metric_name in field_mapping.items():
        if source_field in data:
            value = data[source_field]
            if value is not None:
                try:
                    float_val = float(value)
                    # Handle charging_power which can be negative (discharge)
                    if source_field == "charging_power":
                        if float_val >= 0:
                            METRICS["battery_charge"].labels(**labels).set(float_val)
                            METRICS["battery_discharge"].labels(**labels).set(0)
                        else:
                            METRICS["battery_charge"].labels(**labels).set(0)
                            METRICS["battery_discharge"].labels(**labels).set(abs(float_val))
                    else:
                        METRICS[metric_name].labels(**labels).set(float_val)
                    logger.debug(f"Updated {metric_name} = {value}")
                except (ValueError, TypeError) as e:
                    logger.warning(f"Could not set {metric_name} from {value}: {e}")


def mqtt_message_callback(session, topic, message, data, model, device_sn, valueupdate):
    """Callback for MQTT messages - updates Prometheus metrics."""
    if not valueupdate or not device_sn:
        return

    device_name = device_names.get(device_sn, device_sn)
    logger.debug(f"MQTT update for {device_name} ({device_sn})")

    # Get the mqtt_data for this device from the session
    mqtt_data = session.mqtt_data.get(device_sn, {})
    if mqtt_data:
        update_metrics(device_sn, device_name, mqtt_data)


async def authenticate_with_retry(myapi, max_retries: int = 5) -> bool:
    """Authenticate with exponential backoff retry."""
    for attempt in range(1, max_retries + 1):
        try:
            logger.info(f"Authentication attempt {attempt}/{max_retries}...")
            result = await myapi.async_authenticate(restart=True)
            if result:
                logger.info("Authentication successful")
                return True
            logger.error(
                "Authentication returned False (missing auth_token or user_id in response)"
            )
        except Exception as e:
            logger.error(f"Authentication exception: {type(e).__name__}: {e}")

        if attempt < max_retries:
            delay = min(30 * (2 ** (attempt - 1)), 300)  # 30s, 60s, 120s, 240s, 300s
            logger.info(f"Retrying authentication in {delay}s...")
            await asyncio.sleep(delay)

    return False


async def run_mqtt_session() -> None:
    """Run the MQTT session and update metrics on incoming messages."""
    from api import api

    email = os.environ.get("ANKER_EMAIL")
    password = os.environ.get("ANKER_PASSWORD")
    country = os.environ.get("ANKER_COUNTRY", "US")

    if not email or not password:
        logger.error("ANKER_EMAIL and ANKER_PASSWORD environment variables required")
        sys.exit(1)

    logger.info(f"Connecting with account: {email}, country: {country}")

    async with ClientSession() as websession:
        myapi = api.AnkerSolixApi(
            email,
            password,
            country,
            websession,
            logger,
        )

        # Authenticate with retry
        if not await authenticate_with_retry(myapi):
            logger.error("All authentication attempts failed, exiting")
            sys.exit(1)

        # Get initial device list
        logger.info("Fetching site and device information...")
        await myapi.update_sites()
        await myapi.update_device_details()

        devices = myapi.devices
        if not devices:
            logger.error("No devices found")
            sys.exit(1)

        logger.info(f"Found {len(devices)} device(s)")

        # Build device name map and collect device info
        topics: set[str] = set()
        trigger_devices: set[str] = set()

        for sn, device in devices.items():
            name = device.get("name", device.get("alias_name", "Unknown"))
            dev_type = device.get("type", "Unknown")
            device_pn = device.get("device_pn", "")
            mqtt_supported = device.get("mqtt_supported", False)

            device_names[sn] = name
            logger.info(f"  - {name} (SN: {sn}, Type: {dev_type}, PN: {device_pn}, MQTT: {mqtt_supported})")

            if mqtt_supported:
                trigger_devices.add(sn)
                # Add root topic for this device
                # Topic format: app_name/product_code/device_sn/#
                if device_pn:
                    topics.add(f"/{device_pn}/{sn}/#")

        if not trigger_devices:
            logger.warning("No MQTT-capable devices found, falling back to cloud polling only")

        # Start MQTT session
        logger.info("Starting MQTT session...")
        mqtt_session = await myapi.startMqttSession(message_callback=mqtt_message_callback)

        if mqtt_session:
            logger.info("MQTT session started successfully")

            # Build proper topics using the session's get_topic_prefix method
            topics = set()
            for sn, device in devices.items():
                if device.get("mqtt_supported"):
                    # Get data topic prefix (for subscribing)
                    if prefix := mqtt_session.get_topic_prefix(deviceDict=device):
                        topics.add(f"{prefix}#")
                        logger.info(f"Added subscription topic: {prefix}#")
                    # Get command topic prefix (to see commands)
                    if cmd_prefix := mqtt_session.get_topic_prefix(deviceDict=device, publish=True):
                        topics.add(f"{cmd_prefix}#")
                        logger.info(f"Added command topic: {cmd_prefix}#")

            # Start the message poller in background
            logger.info(f"Starting MQTT message poller for {len(trigger_devices)} device(s)")
            logger.info(f"Subscribed topics: {topics}")

            poller_task = asyncio.create_task(
                mqtt_session.message_poller(
                    topics=topics,
                    trigger_devices=trigger_devices,
                    msg_callback=mqtt_message_callback,
                    timeout=60,
                )
            )

            # Also run a periodic update loop to refresh cloud data
            update_interval = int(os.environ.get("UPDATE_INTERVAL", "60"))
            logger.info(f"Starting cloud data refresh (interval: {update_interval}s)")

            try:
                while True:
                    await asyncio.sleep(update_interval)

                    # Refresh cloud data periodically
                    try:
                        await myapi.update_device_details()
                        logger.debug("Cloud data refreshed")

                        # Update metrics from cloud data + MQTT data
                        mqtt_data = mqtt_session.mqtt_data if mqtt_session else {}
                        for sn, device in myapi.devices.items():
                            name = device_names.get(sn, sn)
                            device_mqtt = mqtt_data.get(sn, {})
                            merged = {**device, **device_mqtt}
                            update_metrics(sn, name, merged)

                    except Exception as e:
                        logger.error(f"Error refreshing cloud data: {e}")

            except asyncio.CancelledError:
                logger.info("Update loop cancelled")
                poller_task.cancel()
                try:
                    await poller_task
                except asyncio.CancelledError:
                    pass
        else:
            logger.warning("MQTT session failed, using cloud polling only")

            # Cloud-only polling loop
            update_interval = int(os.environ.get("UPDATE_INTERVAL", "30"))
            logger.info(f"Starting cloud-only metrics collection (interval: {update_interval}s)")

            while True:
                try:
                    await myapi.update_device_details()

                    for sn, device in myapi.devices.items():
                        name = device_names.get(sn, sn)
                        update_metrics(sn, name, device)

                except Exception as e:
                    logger.error(f"Error updating metrics: {e}")

                await asyncio.sleep(update_interval)


async def main() -> None:
    """Main entry point."""
    port = int(os.environ.get("EXPORTER_PORT", "9091"))

    # Start Prometheus HTTP server
    logger.info(f"Starting Prometheus metrics server on port {port}")
    start_http_server(port)

    # Set up signal handlers for graceful shutdown
    loop = asyncio.get_event_loop()
    shutdown_event = asyncio.Event()

    def handle_signal(sig):
        logger.info(f"Received signal {sig}, shutting down...")
        shutdown_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, lambda s=sig: handle_signal(s))

    # Run MQTT session
    mqtt_task = asyncio.create_task(run_mqtt_session())

    # Wait for shutdown signal
    done, pending = await asyncio.wait(
        [mqtt_task, asyncio.create_task(shutdown_event.wait())],
        return_when=asyncio.FIRST_COMPLETED,
    )

    # Cancel remaining tasks
    for task in pending:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    logger.info("Exporter stopped")


if __name__ == "__main__":
    asyncio.run(main())
