# Klippy webhook (Moonraker API) handlers that never shut the printer down.
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import logging


def safe_webhook(printer, handler):
    """Klipper shuts the printer down when a webhook handler raises
    anything but a command error (webhooks._process_request) - also during
    a print.  A request from the network must never do that: an
    unexpected error is logged and answered as a request error."""
    def wrapped(web_request):
        try:
            return handler(web_request)
        except printer.command_error:
            raise           # web_request.error is one too
        except Exception as e:
            logging.exception("phase_correction: %s failed",
                              getattr(handler, "__name__", "webhook"))
            raise web_request.error("phase_correction: internal error (%s: "
                                    "%s), see klippy.log"
                                    % (type(e).__name__, e))
    return wrapped
