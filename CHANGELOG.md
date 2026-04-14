# Changelog

All notable changes to this project will be documented in this file.

## Unreleased

- Prepared the project for public GitHub publishing.
- Reworked the README for reusable RouterOS v7 setup instead of a single local deployment.
- Added a pre-provisioned Grafana dashboard with broad MikroTik coverage across system, interface, Wi-Fi, routing, health, and logs.
- Added RouterOS REST collection for data not exposed cleanly over SNMP.
- Added Loki log ingestion through a RouterOS REST log pusher and optional Promtail syslog receiver.
- Added Prometheus, Alertmanager, Loki, Grafana, and Telegraf Docker Compose services.
- Added baseline alerting rules and Grafana provisioning.
- Documented model-dependent limitations for sensors and advanced RouterOS subsystems.
