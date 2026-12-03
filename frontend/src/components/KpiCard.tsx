"use client";

import React, { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { Card } from "@/components/ui/primitives";
import { cn } from "@/lib/utils";

export function KpiCard({
  label,
  value,
  suffix = "",
  prefix = "",
  decimals = 0,
  subtext,
  icon,
  accent = "primary"
}: {
  label: string;
  value: number;
  suffix?: string;
  prefix?: string;
  decimals?: number;
  subtext?: string;
  icon?: React.ReactNode;
  accent?: "primary" | "success" | "warning" | "info";
}) {
  const [display, setDisplay] = useState(0);

  useEffect(() => {
    const start = performance.now();
    const duration = 550;
    let frame = 0;

    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      setDisplay(value * eased);
      if (t < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [value]);

  const accentClasses = {
    primary: "text-primary bg-primary/10 border-primary/25",
    success: "text-success bg-success/10 border-success/25",
    warning: "text-warning bg-warning/10 border-warning/25",
    info: "text-info bg-info/10 border-info/25"
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.25 }}
    >
      <Card className="flex flex-col justify-between gap-3">
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium uppercase tracking-wider text-muted">{label}</span>
          {icon && (
            <div className={cn("flex h-8 w-8 items-center justify-center rounded-lg border", accentClasses[accent])}>
              {icon}
            </div>
          )}
        </div>
        <div>
          <div className="font-mono text-2xl font-semibold tracking-tight text-foreground">
            {prefix}
            {display.toFixed(decimals)}
            {suffix}
          </div>
          {subtext && <p className="mt-1 text-xs text-muted">{subtext}</p>}
        </div>
      </Card>
    </motion.div>
  );
}
