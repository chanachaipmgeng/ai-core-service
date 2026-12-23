import type { ReactNode } from "react";
import {
  Activity,
  AudioLines,
  BookOpen,
  Boxes,
  Cpu,
  Database,
  FileText,
  FlaskConical,
  Image,
  FolderKanban,
  Gauge,
  KeyRound,
  KeySquare,
  Layers,
  LayoutDashboard,
  ListChecks,
  Plug,
  Radio,
  ScanFace,
  ScrollText,
  Settings,
  ShieldCheck,
  Sparkles,
  Terminal,
} from "lucide-react";
import type { BentoAccentTone } from "../components/bento";
import type { PanelId } from "../services/catalog";

export type GroupMeta = {
  tone: BentoAccentTone;
  shortLabel: string;
  description: string;
  icon: (size?: number) => ReactNode;
};

export const GROUP_META: Record<string, GroupMeta> = {
  operate: {
    tone: "cyan",
    shortLabel: "Ops",
    description: "Projects, keys, media & usage",
    icon: (size = 18) => <Gauge size={size} />,
  },
  labs: {
    tone: "violet",
    shortLabel: "Labs",
    description: "Interactive AI sandboxes & training",
    icon: (size = 18) => <FlaskConical size={size} />,
  },
  services: {
    tone: "sky",
    shortLabel: "Core",
    description: "Queue, RAG, OCR, streams & adapters",
    icon: (size = 18) => <Layers size={size} />,
  },
  console: {
    tone: "emerald",
    shortLabel: "System",
    description: "Fleet health & gateway config",
    icon: (size = 18) => <Terminal size={size} />,
  },
};

export function panelIcon(id: PanelId, size = 16): ReactNode {
  switch (id) {
    case "overview":
      return <LayoutDashboard size={size} />;
    case "projects":
      return <KeyRound size={size} />;
    case "providerKeys":
      return <KeySquare size={size} />;
    case "media":
      return <Database size={size} />;
    case "usage":
      return <Activity size={size} />;
    case "audit":
      return <ScrollText size={size} />;
    case "playground":
      return <Sparkles size={size} />;
    case "train":
      return <Cpu size={size} />;
    case "face":
      return <ScanFace size={size} />;
    case "vision":
      return <Boxes size={size} />;
    case "gateway":
      return <AudioLines size={size} />;
    case "registry":
      return <FolderKanban size={size} />;
    case "jobs":
      return <ListChecks size={size} />;
    case "ocr":
      return <FileText size={size} />;
    case "images":
      return <Image size={size} />;
    case "rag":
      return <BookOpen size={size} />;
    case "streams":
      return <Radio size={size} />;
    case "guardrails":
      return <ShieldCheck size={size} />;
    case "adapters":
      return <Plug size={size} />;
    case "settings":
      return <Settings size={size} />;
  }
}

export function panelTone(id: PanelId): BentoAccentTone {
  switch (id) {
    case "overview":
    case "projects":
    case "providerKeys":
    case "adapters":
      return "cyan";
    case "vision":
    case "face":
    case "streams":
      return "sky";
    case "usage":
    case "registry":
      return "emerald";
    case "playground":
    case "gateway":
    case "rag":
    case "train":
      return "violet";
    case "jobs":
    case "ocr":
    case "images":
    case "media":
      return "amber";
    case "guardrails":
    case "audit":
      return "rose";
    case "settings":
      return "slate";
  }
}
