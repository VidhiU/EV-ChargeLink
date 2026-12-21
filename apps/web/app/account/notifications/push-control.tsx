"use client";

import { useEffect, useState } from "react";
import { checkPushSubscription, disablePushSubscription, enablePushSubscription } from "./push-actions";

function supportsPush() {
  return window.isSecureContext && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

function applicationKey(value: string) {
  const padded = value + "=".repeat((4 - value.length % 4) % 4);
  const raw = window.atob(padded.replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (character) => character.charCodeAt(0));
}

function usesCurrentKey(subscription: PushSubscription, key: Uint8Array) {
  const existing = subscription.options.applicationServerKey;
  if (!existing) return false;
  const bytes = new Uint8Array(existing);
  return bytes.length === key.length && bytes.every((value, index) => value === key[index]);
}

function subscriptionData(subscription: PushSubscription) {
  const data = subscription.toJSON();
  if (!data.endpoint || !data.keys?.p256dh || !data.keys.auth) throw new Error("Browser did not provide encryption keys.");
  return { endpoint: data.endpoint, keys: { p256dh: data.keys.p256dh, auth: data.keys.auth } };
}

export function PushControl({ publicKey }: { publicKey: string | null }) {
  const [supported, setSupported] = useState(false);
  const [subscribed, setSubscribed] = useState(false);
  const [permission, setPermission] = useState<NotificationPermission>("default");
  const [pending, setPending] = useState(true);
  const [message, setMessage] = useState("");

  useEffect(() => {
    let active = true;
    async function check() {
      const available = supportsPush();
      setSupported(available);
      if (!available || !publicKey) {
        setPending(false);
        return;
      }
      setPermission(Notification.permission);
      try {
        const registration = await navigator.serviceWorker.getRegistration("/");
        const subscription = await registration?.pushManager.getSubscription();
        if (subscription && usesCurrentKey(subscription, applicationKey(publicKey)) && Notification.permission === "granted") {
          const result = await checkPushSubscription(subscription.endpoint);
          if (active) {
            setSubscribed(result.subscribed);
            setMessage(result.error ?? "");
          }
        }
      } catch {
        if (active) setMessage("Could not check browser notification settings.");
      } finally {
        if (active) setPending(false);
      }
    }
    void check();
    return () => { active = false; };
  }, [publicKey]);

  async function enable() {
    if (!publicKey) return;
    setPending(true);
    setMessage("");
    try {
      const granted = await Notification.requestPermission();
      setPermission(granted);
      if (granted !== "granted") {
        setMessage("Notification permission was not granted.");
        return;
      }
      await navigator.serviceWorker.register("/push-sw.js");
      const registration = await navigator.serviceWorker.ready;
      const key = applicationKey(publicKey);
      let subscription = await registration.pushManager.getSubscription();
      if (subscription && !usesCurrentKey(subscription, key)) {
        await subscription.unsubscribe();
        subscription = null;
      }
      const subscribe = () => registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
      subscription = subscription ?? await subscribe();
      let result = await enablePushSubscription(subscriptionData(subscription));
      if (result.status === 409) {
        await subscription.unsubscribe();
        subscription = await subscribe();
        result = await enablePushSubscription(subscriptionData(subscription));
      }
      if (result.error) {
        setMessage(result.error);
        return;
      }
      setSubscribed(true);
      setMessage("Browser notifications enabled for this sign-in.");
    } catch (error) {
      setPermission(Notification.permission);
      const denied = error instanceof DOMException &&
        (error.name === "NotAllowedError" || /permission denied/i.test(error.message));
      setMessage(denied
        ? "Browser push registration was denied. Check site and system notification permissions."
        : "The browser could not register for push notifications. Try again.");
    } finally {
      setPending(false);
    }
  }

  async function disable() {
    setPending(true);
    setMessage("");
    try {
      const registration = await navigator.serviceWorker.getRegistration("/");
      const subscription = await registration?.pushManager.getSubscription();
      if (subscription) {
        const result = await disablePushSubscription(subscription.endpoint);
        if (result.error) {
          setMessage(result.error);
          return;
        }
        setSubscribed(false);
        await subscription.unsubscribe();
      }
      setSubscribed(false);
      setMessage("Browser notifications disabled.");
    } catch {
      setMessage("Could not update browser notifications. Try again.");
    } finally {
      setPending(false);
    }
  }

  return <section className="surface roomy">
    <div className="card-heading"><h2>Browser notifications</h2>{subscribed && <span className="badge green">Enabled</span>}</div>
    <p className="muted">Receive booking, account and review alerts on this device while your ChargeLink sign-in is active.</p>
    {!publicKey ? <p className="muted">Browser push is waiting for server configuration.</p> : pending && !supported ?
      <p className="muted" role="status">Checking browser support…</p> : !supported ?
        <p className="muted">This browser or address does not support push notifications.</p> : permission === "denied" ?
          <p className="muted">Allow notifications in your browser's site settings, then reload this page.</p> :
          <button className={subscribed ? "outline-button" : "green-button"} type="button" onClick={subscribed ? disable : enable} disabled={pending}>
            {pending ? "Please wait…" : subscribed ? "Disable on this device" : "Enable browser notifications"}
          </button>}
    {message && <p className="muted" role="status">{message}</p>}
  </section>;
}
