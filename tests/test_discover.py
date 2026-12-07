"""Check discovery parsing without mDNS traffic."""

from unittest.mock import Mock

from zeroconf import IPVersion

from discover import LutronDiscovery


def test_discovery_selects_ipv4_and_strips_service_suffix():
    service = Mock()
    service.name = "Test_Hub._lutron._tcp.local."
    service.parsed_addresses.return_value = ["192.0.2.1"]
    service.port = 8081
    service.server = "hub.local."
    service.properties = {b"model": b"Caseta"}

    found = LutronDiscovery(service_type="_lutron._tcp.local.").parse_mdns_service(service)

    assert found.identifier == "Test_Hub"
    assert found.address == "192.0.2.1"
    assert found.extra_data["properties"] == service.properties
    service.parsed_addresses.assert_called_with(version=IPVersion.V4Only)


def test_discovery_skips_services_without_ipv4():
    service = Mock()
    service.parsed_addresses.side_effect = [["2001:db8::1"], []]

    assert LutronDiscovery(service_type="_lutron._tcp.local.").parse_mdns_service(service) is None
