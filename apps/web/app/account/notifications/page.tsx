import { displayCopy } from "@/lib/display-copy";
import Link from "next/link";
import { redirect } from "next/navigation";
import { api, getSession } from "@/lib/api";
import { istDate, istTime } from "@/lib/booking-ui";
import { readInbox } from "@/app/operations-actions";
import { Empty, OperationsPage } from "@/app/operations-ui";
import { WorkflowForm } from "@/app/workflow-form";
import type { Schema } from "@/lib/contracts";
import { PushControl } from "./push-control";

type Notice = { id: string; message: string; link: string | null; created_at: string; read_at: string | null };

export default async function NotificationPage() {
  const session = await getSession();
  if (!session) redirect("/");
  const [rows, push] = await Promise.all([
    api<Notice[]>("/api/v1/notifications", {}, session.token),
    api<Schema["PushConfiguration"]>("/api/v1/notifications/push/configuration", {}, session.token),
  ]);
  return <OperationsPage account={session.account} active="/account/notifications" title="Notifications">
    <PushControl publicKey={push.public_key} />
    {!rows.length && <Empty>No notifications yet.</Empty>}
    {rows.some((item) => !item.read_at) && <WorkflowForm action={readInbox}><button className="outline-button">Mark all as read</button></WorkflowForm>}
    <ul className="stack-list">{rows.map((item) => <li className="surface row-card" key={item.id}>
      <div>{item.link?.startsWith("/") && !item.link.startsWith("//") ? <Link href={item.link}>{displayCopy(item.message)}</Link> : displayCopy(item.message)}
        <p className="muted">{istDate(item.created_at)} · {istTime(item.created_at)} IST</p></div>
      {!item.read_at && <span className="badge green">New</span>}
    </li>)}</ul>
  </OperationsPage>;
}
