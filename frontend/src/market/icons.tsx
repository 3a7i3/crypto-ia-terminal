import React from "react";

const PATHS = {
  menu: <path d="M3 5h18M3 12h18M3 19h18" />,
  bell: <><path d="M12 3a6 6 0 0 0-6 6v4.5L3.8 17.2h16.4L18 13.5V9a6 6 0 0 0-6-6Z" /><path d="M9.4 17.4a2.7 2.7 0 0 0 5.2 0" /></>,
  down: <path d="m5 9 7 7 7-7" />,
  right: <path d="m8 4 8 8-8 8" />,
  arrow: <path d="M3 12h18M14 5l7 7-7 7" />,
  sliders: <><path d="M2 5h6M13 5h9M2 12h12M19 12h3M2 19h6M13 19h9" /><circle cx="10.5" cy="5" r="2.5" /><circle cx="16.5" cy="12" r="2.5" /><circle cx="10.5" cy="19" r="2.5" /></>,
  warning: <><path d="M12 3 1.8 20.6h20.4Z" /><path d="M12 9.5v5.2M12 17.4v.4" /></>,
  info: <><circle cx="12" cy="12" r="10" /><path d="M12 11v6M12 7v.4" /></>,
  star: <path d="m12 3 2.8 5.8 6.4.9-4.6 4.4 1.1 6.3L12 17.4l-5.7 3 1.1-6.3L2.8 9.7l6.4-.9Z" />,
  minus: <path d="M5 12h14" />,
  plus: <path d="M5 12h14M12 5v14" />,
  expand: <path d="M9 3H3v6M15 3h6v6M9 21H3v-6M15 21h6v-6" />,
  shrink: <path d="M3 9h6V3M21 9h-6V3M3 15h6v6M21 15h-6v6" />,
  close: <path d="m5 5 14 14M19 5 5 19" />,
  alert: <><path d="M10 4a5.5 5.5 0 0 0-5.5 5.5v4L2.5 17h15l-2-3.5v-4A5.5 5.5 0 0 0 10 4Z" /><path d="M7.7 17.2a2.4 2.4 0 0 0 4.6 0M20 6v7M16.8 9.5h6.4" /></>,
};
export type MarketIconName = keyof typeof PATHS;
export const Icon: React.FC<{ name: MarketIconName; size?: number; stroke?: number }> = ({ name, size = 20, stroke = 2 }) =>
  <svg className="mk-icon" viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor" strokeWidth={stroke}
    strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{PATHS[name]}</svg>;
