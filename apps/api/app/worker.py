import logging
from time import sleep

import psycopg

from app.bookings import expire_holds
from app.database import connect
from app.email_links import run_email_delivery
from app.operations import booking_reminders, complete_bookings
from app.payment_worker import capture_local_payment, reconcile_payment_order, reconcile_payout, reconcile_refund
from app.push import run_push_delivery
from app.verification import run_verification

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


if __name__ == "__main__":
    logger.info("Booking hold expiry worker started.")
    while True:
        try:
            with connect() as db:
                expire_holds(db)
            for job in (capture_local_payment, reconcile_payment_order, reconcile_refund, reconcile_payout):
                with connect() as db:
                    job(db)
            with connect() as db:
                complete_bookings(db)
                booking_reminders(db)
            with connect() as db:
                run_verification(db)
            with connect() as db:
                run_push_delivery(db)
            with connect() as db:
                run_email_delivery(db)
        except psycopg.Error:
            logger.exception("Could not expire holds. Retrying shortly.")
        sleep(10)
