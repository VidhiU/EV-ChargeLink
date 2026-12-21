"use client";

import Image from "next/image";
import { useState } from "react";

export function StationGallery({ ids, stationName, stationType }: { ids: string[]; stationName: string; stationType: string }) {
  const [selected, setSelected] = useState(ids[0]);
  const current = ids.includes(selected) ? selected : ids[0];
  if (!current) return null;
  const photoSrc = (id: string) => `/api/station-photos/${id}`;
  return <div className="station-gallery uploaded-gallery">
    <div className="gallery-main">
      <a href={photoSrc(current)} target="_blank" rel="noopener noreferrer" aria-label="Open current station photo in a new tab">
        <Image unoptimized src={photoSrc(current)} width={640} height={360} alt={`${stationName}, photo ${ids.indexOf(current) + 1}`} />
      </a>
      <span className="badge green gallery-label">{stationType === "private" ? "Private host" : "Authorized station"}</span>
    </div>
    {ids.length > 1 && <div className="uploaded-gallery-thumbs" aria-label="Choose station photo">
      {ids.map((id, index) => <button type="button" key={id} onClick={() => setSelected(id)}
        aria-label={`Show photo ${index + 1}`} aria-pressed={current === id}>
        <Image unoptimized src={photoSrc(id)} width={160} height={90} alt="" />
      </button>)}
    </div>}
  </div>;
}
