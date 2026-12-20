/** Ops dataset and gallery copy. The browser lab gallery is not this list. */

export const MEDIA_KINDS = ["dataset", "gallery", "generated"] as const;
export type MediaKind = (typeof MEDIA_KINDS)[number];

export const MEDIA_BOUNDARY =
  "Ops images for this project. Not the product face gallery, enroll database, or attendance source of truth. The Face lab gallery stays in this browser.";

export const LAB_GALLERY_NOTE =
  "Stored in this browser only and not uploaded. Not the product enroll database, attendance, or the project gallery on Datasets.";

export const LAB_GALLERY_KEY = "ai-core-face-gallery-v1";

export type MediaImage = {
  imageId: string;
  projectId: string;
  kind: MediaKind;
  label: string;
  filename: string;
  contentType: string;
  sha256: string;
  storageUri: string;
  bytes: number;
  createdAt: string;
};

export type MediaList = {
  items: MediaImage[];
  projectId: string;
  kind: MediaKind | null;
  artifactBackend: string;
  note: string;
};
