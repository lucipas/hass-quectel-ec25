"""Constants for the Quectel EC25 cellular modem integration."""

DOMAIN = "quectel_ec25"

CONF_PORT = "port"
CONF_BAUDRATE = "baudrate"
CONF_RECIPIENTS = "recipients"
CONF_POLL_INTERVAL = "poll_interval"
CONF_VALIDATE = "validate_connection"

DEFAULT_PORT = "/dev/ttyUSB2"
DEFAULT_BAUDRATE = 115200
DEFAULT_POLL_INTERVAL = 60  # seconds

EVENT_SMS_RECEIVED = "quectel_ec25_sms_received"

SERVICE_SEND_SMS = "send_sms"
SERVICE_MARK_READ = "mark_read"
SERVICE_DELETE_ALL = "delete_all_messages"
