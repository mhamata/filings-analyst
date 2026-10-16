// Every terminal shortcut (D6), listed once so the help sheet cannot drift
// from the key handler's vocabulary. Classic workspace hotkeys are not bound
// inside the terminal.

import { POST_PRINT_DAYS, PRE_PRINT_DAYS } from "./windows/eventState";

export interface Shortcut { keys: readonly string[]; action: string }

export const SHORTCUTS: readonly Shortcut[] = [
  { keys: ["`", "/", "Ctrl/⌘ K"], action: "Focus the command line" },
  { keys: ["↑", "↓"], action: "Move in suggestions, or step through command history when the list is closed" },
  { keys: ["Tab"], action: "Complete the highlighted suggestion" },
  { keys: ["Enter"], action: "Run the command (completes the top suggestion only when the typed word is not valid)" },
  { keys: ["Esc"], action: "Close the list or message, then leave the command line" },
  { keys: ["Alt 1–6"], action: "Switch page: Prep, Live print, Post-mortem, Company, Market, Macro" },
  { keys: ["F6", "Shift F6"], action: "Next or previous window" },
  { keys: ["Shift ←↑→↓"], action: "Move the focused window one cell" },
  { keys: ["Ctrl/⌘ Shift ←↑→↓"], action: "Resize the focused window one cell (minimum 4 × 3)" },
  { keys: ["Ctrl M"], action: "Maximize or restore the focused window (or double-click its title)" },
  { keys: ["Ctrl/⌘ Z"], action: "Undo the last layout change or close" },
  { keys: ["Esc Esc"], action: "Close the focused window" },
  { keys: ["Ctrl/⌘ J"], action: "Ask AI about the focused window (focuses the question box; also each window's AI button)" },
  { keys: ["Enter", "Shift Enter"], action: "In the question box: send, or add a line" },
  { keys: ["Esc"], action: "Close the AI sheet on a narrow screen" },
  { keys: ["1", "3", "Y", "5", "X"], action: "In a market window (GC, ECST, FXC): chart range 1M, 3M, 1Y, 5Y or MAX" },
  { keys: ["↑↓←→", "Enter"], action: "In a market table or grid: move, then chart the row, tile or pair" },
  { keys: ["?"], action: "Show this help" },
];

export const SYNTAX: readonly { example: string; meaning: string }[] = [
  { example: "AAPL", meaning: "Load the issuer into the focused window's link group" },
  { example: "AAPL DES", meaning: "Load the issuer, then open or focus DES" },
  { example: "AAPL FA Q ADJ", meaning: "FA quarterly with the adjusted basis requested" },
  { example: "FA TTM CASH", meaning: "Trailing twelve months cash flow for the focused group" },
  { example: "G 1Y", meaning: "Price chart, one-year range" },
  { example: "$CF", meaning: "$ forces a ticker when it is also a function code (CF Industries, not Filings)" },
  { example: "PREP · LIVE · POST · COMPANY · MARKET · MACRO", meaning: "Switch page" },
  { example: "GC · ECST · FXC", meaning: "Treasury curve, rates and macro tiles, FX cross rates (aliases YC, UST, RATES, FX)" },
  { example: "$NRG · $MAC", meaning: "$ forces a ticker that is also a market code or page word (NRG Energy, Macerich)" },
  { example: "TILE · UNDO · HELP", meaning: "Layout and help" },
];

export const RULES: readonly string[] = [
  "Only the first word can name an issuer. An unknown word refuses the whole command and nothing changes.",
  "A single word that is both a function code and a ticker means the function; type $ before it for the issuer.",
  "One window per function per link group; opening it again focuses the existing window. Filings (CF) is one per page.",
  "Undo covers open, close, split, move, resize, swap, tile and keyboard moves. Link, pin and page changes are not undoable.",
  "Windows never overlap. Drop a window on another window's title bar to swap them.",
  "A pinned window keeps its issuer when its group changes. Commands typed while a pinned window is focused use the Red group.",
  "The layout is saved in this browser only.",
  `Earnings event (EVT): a release stays the current state for ${POST_PRINT_DAYS} days; a scheduled print within ${PRE_PRINT_DAYS} days takes over from an older release. Upcoming, released and 10-Q filed come from the calendar and filings only.`,
];
