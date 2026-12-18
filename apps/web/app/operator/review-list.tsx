import Link from "next/link";
import { istDate } from "@/lib/booking-ui";
import type { Schema } from "@/lib/contracts";

export function ReviewList({ reviews }: { reviews: Schema["StationReview"][] }) {
  return <ul className="activity-list">{reviews.map((review) => <li key={review.booking_id}>
    <strong>{review.rating} / 5</strong> · {review.reviewer} · {istDate(review.created_at)}
    {review.content && <p>{review.content}</p>}
    <Link href={`/operator/bookings/${review.booking_id}`}>View booking</Link>
  </li>)}</ul>;
}
