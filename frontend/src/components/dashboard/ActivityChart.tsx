import { RefreshCw } from 'lucide-react';
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from 'recharts';
import { GlassCard } from '@/components/ui/GlassCard';

export interface ActivityTrendPoint {
  date: string;
  total: number;
  hazardous: number;
  anomalies: number;
}

const DAY_WINDOW_OPTIONS = [7, 30, 90, 365] as const;
export type DayWindow = (typeof DAY_WINDOW_OPTIONS)[number];

interface ActivityChartProps {
  title: string;
  subtitle: string;
  data: ActivityTrendPoint[];
  days: DayWindow;
  onDaysChange: (days: DayWindow) => void;
  loading: boolean;
  unavailable: boolean;
  unavailableMessage?: string;
  emptyMessage?: string;
  onRetry?: () => void;
  testId?: string;
}

function formatAxisDate(val: string): string {
  if (!val) return '';
  const parts = String(val).split('-');
  if (parts.length === 3) {
    return `${Number(parts[1])}/${Number(parts[2])}`;
  }
  const parsed = new Date(val);
  return Number.isNaN(parsed.getTime()) ? val : `${parsed.getMonth() + 1}/${parsed.getDate()}`;
}

function normalizePoints(raw: ActivityTrendPoint[]): ActivityTrendPoint[] {
  return raw
    .filter((p) => p && typeof p.date === 'string' && p.date.length > 0)
    .map((p) => ({
      date: p.date,
      total: Number.isFinite(Number(p.total)) ? Math.max(0, Math.round(Number(p.total))) : 0,
      hazardous: Number.isFinite(Number(p.hazardous)) ? Math.max(0, Math.round(Number(p.hazardous))) : 0,
      anomalies: Number.isFinite(Number(p.anomalies)) ? Math.max(0, Math.round(Number(p.anomalies))) : 0,
    }));
}

export function ActivityChart({
  title,
  subtitle,
  data,
  days,
  onDaysChange,
  loading,
  unavailable,
  unavailableMessage = 'Activity telemetry is temporarily unavailable.',
  emptyMessage = 'No prediction activity recorded in this window.',
  onRetry,
  testId,
}: ActivityChartProps) {
  const normalized = normalizePoints(data);
  const isEmpty = normalized.length === 0;
  const isSinglePoint = normalized.length === 1;
  const hasOverlap = normalized.some(
    (point) =>
      (point.total > 0 && (point.total === point.hazardous || point.total === point.anomalies)) ||
      (point.hazardous > 0 && point.hazardous === point.anomalies)
  );

  // For genuinely empty datasets (distinct from unavailable errors), keep a visible
  // labeled chart frame with integer axes and an explicit empty-state overlay.
  const todayIso = new Date().toISOString().slice(0, 10);
  const chartData = isEmpty
    ? [{ date: todayIso, total: 0, hazardous: 0, anomalies: 0 }]
    : normalized;

  return (
    <GlassCard className="p-6 sm:p-7 min-w-0" data-testid={testId}>
      <div className="flex flex-wrap items-start justify-between gap-4 mb-5">
        <div>
          <h3 className="text-base font-bold m-0 text-[#eef3ff]">{title}</h3>
          <p className="text-xs text-[#8fa3c8] mt-1 mb-0">{subtitle}</p>
        </div>

        <div className="flex items-center gap-1.5" role="group" aria-label={`${title} date range`}>
          {DAY_WINDOW_OPTIONS.map((windowDays) => {
            const active = days === windowDays;
            return (
              <button
                key={windowDays}
                type="button"
                onClick={() => onDaysChange(windowDays)}
                className={`px-2.5 py-1 rounded-lg text-[11px] font-mono transition-colors border ${
                  active
                    ? 'bg-[rgba(90,200,250,0.18)] border-[rgba(90,200,250,0.45)] text-primary-bright font-semibold'
                    : 'bg-[rgba(150,190,255,0.04)] border-[rgba(150,190,255,0.14)] text-[#8fa3c8] hover:text-[#eef3ff] hover:border-[rgba(150,190,255,0.3)]'
                }`}
              >
                {windowDays}d
              </button>
            );
          })}
        </div>
      </div>

      {loading ? (
        <div
          data-testid={testId ? `${testId}-loading` : undefined}
          className="h-[280px] rounded-xl bg-[rgba(120,170,255,0.05)] border border-[rgba(150,190,255,0.12)] animate-pulse flex items-center justify-center font-mono text-xs text-[#8fa3c8]"
        >
          Loading activity series...
        </div>
      ) : unavailable ? (
        <div
          data-testid={testId ? `${testId}-unavailable` : undefined}
          className="h-[280px] flex flex-col items-center justify-center gap-3 text-anomaly-amber font-mono text-sm border border-dashed border-[rgba(255,180,84,0.3)] rounded-xl px-4 text-center"
        >
          <span>{unavailableMessage}</span>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[rgba(255,180,84,0.14)] border border-[rgba(255,180,84,0.35)] text-xs font-mono text-anomaly-amber hover:bg-[rgba(255,180,84,0.24)] transition-colors"
            >
              <RefreshCw size={12} /> Retry
            </button>
          )}
        </div>
      ) : (
        <>
          <div className="relative h-[280px] w-full min-w-0">
            <ResponsiveContainer width="100%" height={280} minWidth={0}>
              <LineChart data={chartData} margin={{ top: 10, right: 16, left: 4, bottom: 5 }}>
                <CartesianGrid
                  strokeDasharray="3 3"
                  stroke="rgba(150,190,255,0.1)"
                  vertical={false}
                />
                <XAxis
                  dataKey="date"
                  stroke="#5c6f94"
                  fontSize={11}
                  tickMargin={10}
                  padding={{ left: isSinglePoint || isEmpty ? 40 : 12, right: isSinglePoint || isEmpty ? 40 : 12 }}
                  tickFormatter={formatAxisDate}
                />
                <YAxis
                  stroke="#5c6f94"
                  fontSize={11}
                  tickMargin={10}
                  width={42}
                  allowDecimals={false}
                  domain={[0, (dataMax: number) => Math.max(1, Math.ceil(dataMax))]}
                />
                {!isEmpty && (
                  <Tooltip
                    contentStyle={{
                      backgroundColor: 'rgba(8,12,22,0.95)',
                      border: '1px solid rgba(150,190,255,0.25)',
                      borderRadius: '8px',
                    }}
                    itemStyle={{ fontFamily: 'JetBrains Mono, monospace', fontSize: '12px' }}
                    labelStyle={{ color: '#8fa3c8', fontSize: '12px', marginBottom: '4px' }}
                    formatter={(value: unknown, name: unknown) => [
                      Number.isFinite(Number(value)) ? Math.round(Number(value)).toLocaleString() : String(value),
                      String(name),
                    ]}
                  />
                )}
                <Legend
                  iconType="circle"
                  wrapperStyle={{ fontSize: '12px', paddingTop: '10px' }}
                />
                <Line
                  type="monotone"
                  dataKey="total"
                  name="Total Predictions"
                  stroke="var(--primary)"
                  strokeWidth={isEmpty ? 0 : 2.5}
                  dot={
                    isEmpty
                      ? false
                      : { r: isSinglePoint ? 7 : 5, fill: 'var(--primary)', stroke: '#05070d', strokeWidth: 1.5 }
                  }
                  activeDot={isEmpty ? false : { r: 8 }}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="hazardous"
                  name="Predicted PHA"
                  stroke="var(--hazard-red)"
                  strokeWidth={isEmpty ? 0 : 2}
                  strokeDasharray="6 4"
                  dot={
                    isEmpty
                      ? false
                      : { r: isSinglePoint ? 5 : 3.8, fill: 'var(--hazard-red)', stroke: '#05070d', strokeWidth: 1.2 }
                  }
                  activeDot={isEmpty ? false : { r: 6.5 }}
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="anomalies"
                  name="Anomaly Flags"
                  stroke="var(--anomaly-amber)"
                  strokeWidth={isEmpty ? 0 : 2}
                  strokeDasharray="2 3"
                  dot={
                    isEmpty
                      ? false
                      : { r: isSinglePoint ? 3.2 : 2.6, fill: 'var(--anomaly-amber)', stroke: '#05070d', strokeWidth: 1 }
                  }
                  activeDot={isEmpty ? false : { r: 5 }}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>

            {isEmpty && (
              <div
                data-testid={testId ? `${testId}-empty` : undefined}
                className="pointer-events-none absolute inset-0 flex items-center justify-center pb-8 px-6"
              >
                <div className="px-4 py-2 rounded-lg bg-[rgba(5,7,13,0.82)] border border-[rgba(150,190,255,0.2)] text-[#c7d3ee] font-mono text-xs text-center">
                  {emptyMessage}
                </div>
              </div>
            )}
          </div>

          {!isEmpty && (isSinglePoint || hasOverlap) && (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-[#7c93bc]">
              {isSinglePoint && (
                <span>
                  Single-day record ({normalized[0].date}): markers plotted for Total ({normalized[0].total}), Predicted PHA ({normalized[0].hazardous}), and Anomaly Flags ({normalized[0].anomalies}).
                </span>
              )}
              {hasOverlap && (
                <span>
                  Coincident series use concentric markers and distinct dashed strokes.
                </span>
              )}
            </div>
          )}
        </>
      )}
    </GlassCard>
  );
}
