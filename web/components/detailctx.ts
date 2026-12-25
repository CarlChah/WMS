"use client";
import { createContext, useContext } from "react";

export type DetailKind = "order" | "task" | "sku" | "worker" | "inbound" | "departure";
/** Opens the side panel with everything about one order, task, product, person or truck, from any screen. */
export const DetailCtx = createContext<{ open: (kind: DetailKind, id: number) => void; close: () => void }>({ open: () => {}, close: () => {} });
export const useDetail = () => useContext(DetailCtx);
