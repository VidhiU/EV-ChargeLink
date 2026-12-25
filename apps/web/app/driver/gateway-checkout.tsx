"use client";

import Script from "next/script";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { startGatewayCheckout, verifyGatewayCheckout } from "@/app/booking-actions";
import { rupees } from "@/lib/booking-ui";

type RazorpayResult = { razorpay_order_id: string; razorpay_payment_id: string; razorpay_signature: string };
type RazorpayCheckoutInstance = { open(): void; on(event: string, handler: () => void): void };
type RazorpayOptions = {
  key: string; order_id: string; amount: number; currency: string; name: string; description: string;
  handler: (result: RazorpayResult) => void; modal: { ondismiss: () => void }; theme: { color: string };
};

export function RefreshPaymentStatus() {
  const router = useRouter();
  useEffect(() => {
    const timer = window.setInterval(() => router.refresh(), 5000);
    return () => window.clearInterval(timer);
  }, [router]);
  return <button className="outline-button" type="button" onClick={() => router.refresh()}>Refresh payment status</button>;
}

export function RazorpayCheckout({ bookingId, amount }: { bookingId: string; amount: number }) {
  const router = useRouter();
  const [ready, setReady] = useState(false);
  const [pending, setPending] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState("");

  async function openCheckout() {
    setPending(true);
    setError("");
    try {
      const result = await startGatewayCheckout(bookingId);
      const checkout = result.checkout;
      const Razorpay = (window as Window & { Razorpay?: new (options: RazorpayOptions) => RazorpayCheckoutInstance }).Razorpay;
      if (!checkout?.order_id || !checkout.public_key || !Razorpay) {
        setError(result.error || "The test checkout is unavailable. Try again.");
        setPending(false);
        return;
      }
      const instance = new Razorpay({ key: checkout.public_key, order_id: checkout.order_id,
        amount: checkout.amount_paise, currency: checkout.currency, name: "ChargeLink", description: "EV charging reservation (test mode)",
        theme: { color: "#075d50" }, modal: { ondismiss: () => { setPending(false); router.refresh(); } },
        handler: async (payment) => {
          try {
            const verified = await verifyGatewayCheckout(bookingId, { order_id: payment.razorpay_order_id,
              payment_id: payment.razorpay_payment_id, signature: payment.razorpay_signature });
            if (verified.error) setError(verified.error);
            else setWaiting(true);
          } catch {
            setWaiting(true);
            setError("Waiting for the server to reconcile your test payment.");
          } finally {
            setPending(false);
            router.refresh();
          }
        },
      });
      instance.on("payment.failed", () => { setError("Test payment declined. Retry before the hold expires."); setPending(false); router.refresh(); });
      instance.open();
    } catch {
      setError("The test checkout is temporarily unavailable.");
      setPending(false);
    }
  }

  return <div className="stack-list">
    <Script src="https://checkout.razorpay.com/v1/checkout.js" strategy="afterInteractive" onReady={() => setReady(true)}
      onError={() => setError("Could not load the Razorpay test checkout.")} />
    <p className="muted">Razorpay Test Mode · No real money will be charged.</p>
    {error && <p className="form-error" role="alert">{error}</p>}
    {waiting ? <><p className="muted" role="status">Waiting for verified payment capture.</p><RefreshPaymentStatus /></> :
      <button className="green-button" type="button" disabled={!ready || pending} onClick={openCheckout}>
        {pending ? "Opening checkout…" : `Pay ${rupees(amount)} in test mode`}
      </button>}
  </div>;
}
