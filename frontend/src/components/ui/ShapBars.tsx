import { motion } from "framer-motion";

export interface ShapFeature {
  name: string;
  value: number;
}

interface ShapBarsProps {
  features: ShapFeature[];
  baseValue?: number | null;
  outputSpace?: string | null;
}

export function ShapBars({ features, baseValue, outputSpace }: ShapBarsProps) {
  const displayFeatures = features.map((f) => ({
    name: f.name.replace(/^(num__|cat__)/, ""),
    value: f.value,
  }));

  const rawMax = Math.max(
    0.05,
    ...displayFeatures.map((f) => Math.abs(f.value))
  );
  const scaleMax = Math.max(0.1, Math.ceil(rawMax * 10) / 10);
  const halfScale = scaleMax / 2;
  const decimals = scaleMax >= 1 ? 1 : 2;
  const formatTick = (val: number) => val.toFixed(decimals);
  const spaceLabel = outputSpace ? outputSpace.replace(/_/g, " ") : "SHAP contribution";

  return (
    <div className="w-full relative py-2">
      {(baseValue != null || outputSpace) && (
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4 px-1 text-[11px] font-mono text-[#8fa3c8]">
          {baseValue != null && (
            <span>
              Base value:{" "}
              <span className="text-[#eef3ff] font-semibold">
                {baseValue.toFixed(4)}
              </span>
            </span>
          )}
          {outputSpace && (
            <span>
              Output space:{" "}
              <span className="text-primary-bright font-semibold">
                {spaceLabel}
              </span>
            </span>
          )}
        </div>
      )}

      <div className="relative">
        <div className="flex flex-col gap-3 relative z-10">
          {displayFeatures.map((feature, i) => {
            const isHazardousPush = feature.value > 0;
            const widthPercent = Math.min(
              (Math.abs(feature.value) / scaleMax) * 90,
              90
            );
            const barColor = isHazardousPush
              ? "var(--hazard-red)"
              : "var(--accent-lime)";
            const formattedValue = `${feature.value > 0 ? "+" : ""}${feature.value.toFixed(3)}`;

            return (
              <div
                key={feature.name}
                className="flex items-center w-full relative min-h-7 gap-3"
              >
                {/* Fixed-width left label column (rendered once) */}
                <div className="w-44 sm:w-52 shrink-0 text-right">
                  <span
                    className="text-[13px] font-mono font-medium text-[#eef3ff] truncate block"
                    title={feature.name}
                  >
                    {feature.name}
                  </span>
                </div>

                {/* Centered diverging bar axis column */}
                <div className="flex-1 relative flex items-center h-7 min-w-0">
                  {/* Row grid lines aligned to axis */}
                  <div className="absolute inset-0 pointer-events-none">
                    <div className="absolute inset-y-0 left-[5%] w-px border-l border-dashed border-[rgba(150,190,255,0.06)]" />
                    <div className="absolute inset-y-0 left-[27.5%] w-px border-l border-dashed border-[rgba(150,190,255,0.06)]" />
                    <div className="absolute inset-y-0 left-[50%] w-px bg-[rgba(150,190,255,0.22)]" />
                    <div className="absolute inset-y-0 left-[72.5%] w-px border-l border-dashed border-[rgba(150,190,255,0.06)]" />
                    <div className="absolute inset-y-0 left-[95%] w-px border-l border-dashed border-[rgba(150,190,255,0.06)]" />
                  </div>

                  {/* Left half: <= 0 pushes toward Non-Hazardous */}
                  <div className="flex-1 flex justify-end items-center pr-1 min-w-0 relative z-10">
                    {!isHazardousPush ? (
                      <motion.div
                        className="h-2.5 rounded-l-sm"
                        style={{
                          backgroundColor: barColor,
                          filter: `drop-shadow(0 0 6px ${barColor})`,
                        }}
                        initial={{ width: 0 }}
                        animate={{ width: `${widthPercent}%` }}
                        transition={{
                          delay: i * 0.08,
                          duration: 0.45,
                          ease: "easeOut",
                        }}
                      />
                    ) : (
                      <span
                        className="text-xs font-mono font-bold opacity-90 shrink-0 pr-1.5"
                        style={{ color: barColor }}
                      >
                        {formattedValue}
                      </span>
                    )}
                  </div>

                  {/* Center axis line spacer */}
                  <div className="w-px h-full bg-[rgba(150,190,255,0.28)] shrink-0 z-20" />

                  {/* Right half: > 0 pushes toward Hazardous */}
                  <div className="flex-1 flex justify-start items-center pl-1 min-w-0 relative z-10">
                    {isHazardousPush ? (
                      <motion.div
                        className="h-2.5 rounded-r-sm"
                        style={{
                          backgroundColor: barColor,
                          filter: `drop-shadow(0 0 6px ${barColor})`,
                        }}
                        initial={{ width: 0 }}
                        animate={{ width: `${widthPercent}%` }}
                        transition={{
                          delay: i * 0.08,
                          duration: 0.45,
                          ease: "easeOut",
                        }}
                      />
                    ) : (
                      <span
                        className="text-xs font-mono font-bold opacity-90 shrink-0 pl-1.5"
                        style={{ color: barColor }}
                      >
                        {formattedValue}
                      </span>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {/* X-Axis Scale aligned to the diverging bar axis column */}
        <div className="flex items-start gap-3 mt-4">
          <div className="w-44 sm:w-52 shrink-0" />
          <div className="flex-1 min-w-0">
            <div className="relative h-6 border-t border-[rgba(150,190,255,0.15)] text-[11px] font-mono text-[#8fa3c8] font-medium">
              <div className="absolute left-[5%] -translate-x-1/2 mt-2">
                -{formatTick(scaleMax)}
              </div>
              <div className="absolute left-[27.5%] -translate-x-1/2 mt-2">
                -{formatTick(halfScale)}
              </div>
              <div className="absolute left-[50%] -translate-x-1/2 mt-2 text-white">
                0
              </div>
              <div className="absolute left-[72.5%] -translate-x-1/2 mt-2">
                +{formatTick(halfScale)}
              </div>
              <div className="absolute left-[95%] -translate-x-1/2 mt-2">
                +{formatTick(scaleMax)}
              </div>

              {/* Tick marks */}
              <div className="absolute left-[5%] top-[-1px] w-px h-2 bg-[rgba(150,190,255,0.3)]" />
              <div className="absolute left-[27.5%] top-[-1px] w-px h-2 bg-[rgba(150,190,255,0.3)]" />
              <div className="absolute left-[50%] top-[-1px] w-px h-2.5 bg-[rgba(150,190,255,0.5)]" />
              <div className="absolute left-[72.5%] top-[-1px] w-px h-2 bg-[rgba(150,190,255,0.3)]" />
              <div className="absolute left-[95%] top-[-1px] w-px h-2 bg-[rgba(150,190,255,0.3)]" />
            </div>
            <div className="text-center mt-2 text-[10px] font-mono uppercase tracking-wider text-[#5c6f94]">
              {spaceLabel}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
