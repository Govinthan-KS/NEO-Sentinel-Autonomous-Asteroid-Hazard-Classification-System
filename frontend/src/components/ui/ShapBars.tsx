import { useState } from "react";
import { motion } from "framer-motion";
import { ChevronDown, ChevronUp } from "lucide-react";

export interface ShapFeature {
  name: string;
  value: number;
  rawValue?: number;
}

interface ShapBarsProps {
  features: ShapFeature[];
  baseValue?: number | null;
  outputSpace?: string | null;
  actualPhaProbability?: number | null;
}

const FEATURE_LABELS: Record<string, string> = {
  absolute_magnitude_h: "Absolute Magnitude (H)",
  estimated_diameter_min_km: "Estimated Diameter Min (km)",
  estimated_diameter_max_km: "Estimated Diameter Max (km)",
  relative_velocity_kmph: "Relative Velocity (km/h)",
  miss_distance_km: "Miss Distance (km)",
  orbiting_body_Earth: "Orbiting Body: Earth",
};

function formatShapFeatureName(rawName: string): string {
  const cleaned = rawName.replace(/^(num__|cat__)/, "");
  if (FEATURE_LABELS[cleaned]) {
    return FEATURE_LABELS[cleaned];
  }
  if (cleaned.startsWith("orbiting_body_")) {
    return `Orbiting Body: ${cleaned.replace("orbiting_body_", "")}`;
  }
  return cleaned
    .split("_")
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function formatSigned(val: number, digits = 3): string {
  if (Math.abs(val) < 0.0005 && digits === 3) {
    return "0.000";
  }
  return `${val > 0 ? "+" : ""}${val.toFixed(digits)}`;
}

// Each diverging half reserves 72% for bars (36% of total axis width) and 28%
// outside the bar tip so numerical labels always sit cleanly at the outer ends.
const MAX_BAR_HALF_PERCENT = 72;

export function ShapBars({
  features,
  baseValue,
  outputSpace,
  actualPhaProbability,
}: ShapBarsProps) {
  const [showTechnicalDetails, setShowTechnicalDetails] = useState(false);

  const displayFeatures = features.map((f) => {
    const cleaned = f.name.replace(/^(num__|cat__)/, "");
    return {
      rawName: cleaned,
      label: formatShapFeatureName(f.name),
      value: f.value,
      rawValue: f.rawValue,
    };
  });

  const rawMax = Math.max(
    0.05,
    ...displayFeatures.map((f) => Math.abs(f.value))
  );
  const scaleMax = Math.max(0.1, Math.ceil(rawMax * 10) / 10);
  const halfScale = scaleMax / 2;
  const decimals = scaleMax >= 1 ? 1 : 2;
  const formatTick = (val: number) => val.toFixed(decimals);

  const normalizedSpace = (outputSpace || "").toLowerCase();
  const isProbabilitySpace = normalizedSpace === "probability";
  const spaceLabel = outputSpace
    ? outputSpace.replace(/_/g, " ")
    : "SHAP contribution";

  const shapSum = displayFeatures.reduce((sum, item) => sum + item.value, 0);
  const reconstructed = baseValue != null ? baseValue + shapSum : null;
  const additivityDelta =
    isProbabilitySpace && reconstructed != null && actualPhaProbability != null
      ? Math.abs(reconstructed - actualPhaProbability)
      : null;

  const hasTechnicalDetails = baseValue != null || outputSpace != null;

  return (
    <div className="w-full relative py-1" data-testid="shap-bars">
      {/* Primary Visual: Diverging Horizontal Bar Chart */}
      <div className="relative">
        <div className="flex flex-col gap-3.5 relative z-10">
          {displayFeatures.map((feature, i) => {
            const isPositivePush = feature.value > 0;
            const widthPercent = Math.min(
              (Math.abs(feature.value) / scaleMax) * MAX_BAR_HALF_PERCENT,
              MAX_BAR_HALF_PERCENT
            );
            // Cyan (--primary) for non-PHA push (<= 0), red/pink (--hazard-red) for PHA push (> 0).
            const barColor = isPositivePush
              ? "var(--hazard-red)"
              : "var(--primary)";
            const formattedValue = formatSigned(feature.value, 3);

            return (
              <div
                key={feature.rawName}
                className="flex items-center w-full relative min-h-7 gap-3"
                data-testid={`shap-row-${feature.rawName}`}
              >
                {/* Fixed-width human-readable left label column */}
                <div className="w-44 sm:w-56 shrink-0 text-right">
                  <span
                    className="text-[12px] sm:text-[13px] font-medium text-[#eef3ff] truncate block"
                    title={
                      feature.rawValue != null
                        ? `${feature.label} (input: ${feature.rawValue})`
                        : feature.label
                    }
                  >
                    {feature.label}
                  </span>
                </div>

                {/* Centered diverging bar axis column */}
                <div className="flex-1 relative flex items-center h-7 min-w-0">
                  {/* Row grid lines aligned to ticks (14%, 32%, 50%, 68%, 86%) */}
                  <div className="absolute inset-0 pointer-events-none">
                    <div className="absolute inset-y-0 left-[14%] w-px border-l border-dashed border-[rgba(150,190,255,0.07)]" />
                    <div className="absolute inset-y-0 left-[32%] w-px border-l border-dashed border-[rgba(150,190,255,0.07)]" />
                    <div className="absolute inset-y-0 left-[50%] w-px bg-[rgba(150,190,255,0.28)]" />
                    <div className="absolute inset-y-0 left-[68%] w-px border-l border-dashed border-[rgba(150,190,255,0.07)]" />
                    <div className="absolute inset-y-0 left-[86%] w-px border-l border-dashed border-[rgba(150,190,255,0.07)]" />
                  </div>

                  {/* Left half: <= 0 pushes toward Predicted non-PHA (label at outer left bar end) */}
                  <div className="w-1/2 flex justify-end items-center pr-0.5 min-w-0 relative z-10 gap-1.5">
                    {!isPositivePush && (
                      <>
                        <span
                          data-shap-value-for={feature.rawName}
                          data-shap-side="left"
                          className="text-[11px] font-mono font-semibold shrink-0 whitespace-nowrap"
                          style={{ color: barColor }}
                        >
                          {formattedValue}
                        </span>
                        <motion.div
                          data-shap-bar-for={feature.rawName}
                          data-shap-direction="negative"
                          className="h-3 rounded-l-sm shrink-0"
                          style={{
                            backgroundColor: barColor,
                            boxShadow: `0 0 10px rgba(90, 200, 250, 0.35)`,
                            minWidth: Math.abs(feature.value) > 0 ? "2px" : "0px",
                          }}
                          initial={{ width: 0 }}
                          animate={{ width: `${widthPercent}%` }}
                          transition={{
                            delay: i * 0.06,
                            duration: 0.4,
                            ease: "easeOut",
                          }}
                        />
                      </>
                    )}
                  </div>

                  {/* Center zero-axis line */}
                  <div className="w-px h-full bg-[rgba(150,190,255,0.38)] shrink-0 z-20" />

                  {/* Right half: > 0 pushes toward Predicted PHA (label at outer right bar end) */}
                  <div className="w-1/2 flex justify-start items-center pl-0.5 min-w-0 relative z-10 gap-1.5">
                    {isPositivePush && (
                      <>
                        <motion.div
                          data-shap-bar-for={feature.rawName}
                          data-shap-direction="positive"
                          className="h-3 rounded-r-sm shrink-0"
                          style={{
                            backgroundColor: barColor,
                            boxShadow: `0 0 10px rgba(255, 84, 112, 0.35)`,
                            minWidth: "2px",
                          }}
                          initial={{ width: 0 }}
                          animate={{ width: `${widthPercent}%` }}
                          transition={{
                            delay: i * 0.06,
                            duration: 0.4,
                            ease: "easeOut",
                          }}
                        />
                        <span
                          data-shap-value-for={feature.rawName}
                          data-shap-side="right"
                          className="text-[11px] font-mono font-semibold shrink-0 whitespace-nowrap"
                          style={{ color: barColor }}
                        >
                          {formattedValue}
                        </span>
                      </>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {/* Shared zero-centered X-Axis Scale aligned to exact 14% / 32% / 50% / 68% / 86% bar coordinates */}
        <div className="flex items-start gap-3 mt-4">
          <div className="w-44 sm:w-56 shrink-0" />
          <div className="flex-1 min-w-0">
            <div className="relative h-6 border-t border-[rgba(150,190,255,0.18)] text-[11px] font-mono text-[#8fa3c8] font-medium">
              <div className="absolute left-[14%] -translate-x-1/2 mt-2">
                -{formatTick(scaleMax)}
              </div>
              <div className="absolute left-[32%] -translate-x-1/2 mt-2">
                -{formatTick(halfScale)}
              </div>
              <div className="absolute left-[50%] -translate-x-1/2 mt-2 text-white">
                0
              </div>
              <div className="absolute left-[68%] -translate-x-1/2 mt-2">
                +{formatTick(halfScale)}
              </div>
              <div className="absolute left-[86%] -translate-x-1/2 mt-2">
                +{formatTick(scaleMax)}
              </div>

              {/* Tick marks */}
              <div className="absolute left-[14%] top-[-1px] w-px h-2 bg-[rgba(150,190,255,0.3)]" />
              <div className="absolute left-[32%] top-[-1px] w-px h-2 bg-[rgba(150,190,255,0.3)]" />
              <div className="absolute left-[50%] top-[-1px] w-px h-2.5 bg-[rgba(150,190,255,0.55)]" />
              <div className="absolute left-[68%] top-[-1px] w-px h-2 bg-[rgba(150,190,255,0.3)]" />
              <div className="absolute left-[86%] top-[-1px] w-px h-2 bg-[rgba(150,190,255,0.3)]" />
            </div>
            <div className="flex flex-wrap items-center justify-between gap-2 mt-2.5 text-[10px] font-mono uppercase tracking-wider text-[#7c93bc]">
              <span className="text-primary-bright">← Toward Predicted non-PHA</span>
              <span className="text-hazard-red">Toward Predicted PHA →</span>
            </div>
          </div>
        </div>
      </div>

      {/* Compact Verification Footer + Expandable Technical Details */}
      {(additivityDelta != null || hasTechnicalDetails) && (
        <div className="mt-5 pt-4 border-t border-[rgba(150,190,255,0.12)]">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              {additivityDelta != null && (
                <span
                  data-testid="shap-additivity-badge"
                  className={`px-2 py-0.5 rounded text-[11px] font-mono border ${
                    additivityDelta < 0.001
                      ? "bg-[rgba(163,230,53,0.1)] border-[rgba(163,230,53,0.32)] text-accent-bright"
                      : "bg-[rgba(255,180,84,0.14)] border-[rgba(255,180,84,0.35)] text-anomaly-amber"
                  }`}
                >
                  {additivityDelta < 0.001
                    ? "Additivity verified"
                    : `Δ=${additivityDelta.toFixed(4)}`}
                </span>
              )}
            </div>

            {hasTechnicalDetails && (
              <button
                type="button"
                aria-expanded={showTechnicalDetails}
                data-testid="shap-technical-details-toggle"
                onClick={() => setShowTechnicalDetails((prev) => !prev)}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-[rgba(150,190,255,0.06)] border border-[rgba(150,190,255,0.18)] text-[11px] font-mono text-[#a9b8d9] hover:text-[#eef3ff] hover:border-[rgba(150,190,255,0.35)] transition-colors"
              >
                Technical Details
                {showTechnicalDetails ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
              </button>
            )}
          </div>

          {hasTechnicalDetails && showTechnicalDetails && (
            <div
              data-testid="shap-technical-details"
              className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 mt-3.5 p-3.5 rounded-xl bg-[rgba(120,170,255,0.05)] border border-[rgba(150,190,255,0.14)] text-[11px] font-mono text-[#8fa3c8]"
            >
              <div>
                <div className="uppercase tracking-wider text-[10px] text-[#7c93bc] mb-0.5">
                  {isProbabilitySpace ? "Baseline P(PHA)" : "Base Value"}
                </div>
                <div className="text-[#eef3ff] font-semibold text-xs">
                  {baseValue != null
                    ? isProbabilitySpace
                      ? `${baseValue.toFixed(4)} (${(baseValue * 100).toFixed(1)}%)`
                      : baseValue.toFixed(4)
                    : "—"}
                </div>
              </div>

              <div>
                <div className="uppercase tracking-wider text-[10px] text-[#7c93bc] mb-0.5">
                  Sum of Contributions
                </div>
                <div
                  className="font-semibold text-xs"
                  style={{
                    color: shapSum > 0 ? "var(--hazard-red)" : "var(--primary)",
                  }}
                >
                  {formatSigned(shapSum, 4)}
                </div>
              </div>

              <div>
                <div className="uppercase tracking-wider text-[10px] text-[#7c93bc] mb-0.5">
                  {isProbabilitySpace ? "Reconstructed P(PHA)" : "Reconstructed Score"}
                </div>
                <div className="text-[#eef3ff] font-semibold text-xs">
                  {reconstructed != null
                    ? isProbabilitySpace
                      ? `${reconstructed.toFixed(4)} (${(reconstructed * 100).toFixed(1)}%)`
                      : reconstructed.toFixed(4)
                    : "—"}
                </div>
              </div>

              <div>
                <div className="uppercase tracking-wider text-[10px] text-[#7c93bc] mb-0.5">
                  Output Space
                </div>
                <div className="text-[#eef3ff] font-semibold text-xs">
                  {spaceLabel}
                  {additivityDelta != null ? ` · Δ=${additivityDelta.toFixed(4)}` : ""}
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
