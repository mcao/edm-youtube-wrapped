import { useReducedMotion } from 'framer-motion'
import { useId } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  formatCompactHours,
  formatHour,
  formatListens,
  formatMonthName,
  resolveWrappedYear,
} from '../lib/format'
import type { ListeningRhythm, MonthlyListening } from '../lib/types'

interface MonthlyRow {
  month: string
  label: string
  fullMonth: string
  hours: number
  listen_count: number
}

interface RhythmTile {
  id: string
  label: string
  value: string
  detail?: string
  tone: 'acid' | 'teal' | 'paper' | 'ember'
}

const TONE_CLASSES: Record<RhythmTile['tone'], string> = {
  acid: 'text-acid',
  teal: 'text-teal',
  paper: 'text-paper',
  ember: 'text-ember',
}

function buildRhythmTiles(rhythm: ListeningRhythm): RhythmTile[] {
  const tiles: RhythmTile[] = []

  if (rhythm.peak_month) {
    tiles.push({
      id: 'peak-month',
      label: 'Peak month',
      value: `${formatMonthName(rhythm.peak_month)} · ${formatCompactHours(rhythm.peak_month_hours)}`,
      tone: 'acid',
    })
  }

  if (Number.isFinite(rhythm.active_days) && rhythm.active_days > 0) {
    tiles.push({
      id: 'active-days',
      label: 'Active days',
      value: `${rhythm.active_days} ${rhythm.active_days === 1 ? 'day' : 'days'}`,
      tone: 'teal',
    })
  }

  if (rhythm.peak_weekday) {
    tiles.push({
      id: 'peak-weekday',
      label: 'Peak day',
      value: rhythm.peak_weekday,
      tone: 'paper',
    })
  }

  if (rhythm.peak_period || rhythm.peak_hour !== null) {
    const formattedHour =
      rhythm.peak_hour !== null ? formatHour(rhythm.peak_hour, rhythm.timezone) : undefined
    tiles.push({
      id: 'peak-window',
      label: 'Peak window',
      value: rhythm.peak_period ?? formattedHour ?? '',
      detail: rhythm.peak_period ? formattedHour : undefined,
      tone: 'ember',
    })
  }

  return tiles
}

function resolvePeakRow(rows: MonthlyRow[], rhythm?: ListeningRhythm | null): MonthlyRow | null {
  if (rhythm?.peak_month) {
    const target = rhythm.peak_month.trim().toLowerCase()
    const targetFull = formatMonthName(rhythm.peak_month).toLowerCase()
    const matched = rows.find(
      (row) =>
        row.month.toLowerCase() === target ||
        row.label.toLowerCase() === target ||
        row.fullMonth.toLowerCase() === targetFull,
    )
    if (matched && matched.hours > 0) {
      return matched
    }
  }

  let peak: MonthlyRow | null = null
  for (const row of rows) {
    if (row.hours > 0 && (!peak || row.hours > peak.hours)) {
      peak = row
    }
  }
  return peak
}

export function ListeningTimeline({
  data,
  rhythm,
  year,
}: {
  data: MonthlyListening[]
  rhythm?: ListeningRhythm | null
  year?: number
}) {
  const prefersReducedMotion = useReducedMotion()
  const gradientId = useId().replace(/:/g, '')
  const resolvedYear = resolveWrappedYear(year)

  const rows: MonthlyRow[] = data.map((entry) => ({
    month: entry.month,
    label: entry.label,
    fullMonth: formatMonthName(entry.month || entry.label),
    hours: Math.round(entry.hours * 10) / 10,
    listen_count: entry.listen_count,
  }))

  const activeMonths = rows.filter((row) => row.hours > 0)

  if (!rows.length || activeMonths.length === 0) {
    return (
      <p className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-6 text-sm text-fog">
        No monthly listening activity recorded for {resolvedYear} yet.
      </p>
    )
  }

  const peakRow = resolvePeakRow(rows, rhythm)
  const peakMonthKey = peakRow?.month ?? null
  const peakMonthName = rhythm?.peak_month
    ? formatMonthName(rhythm.peak_month)
    : (peakRow?.fullMonth ?? activeMonths[0].fullMonth)
  const peakHours = rhythm?.peak_month
    ? rhythm.peak_month_hours
    : (peakRow?.hours ?? activeMonths[0].hours)

  const activeMonthWord = activeMonths.length === 1 ? 'month' : 'months'
  const chartLabel = `Monthly listening hours bar chart for ${resolvedYear} across ${activeMonths.length} active ${activeMonthWord}, peaking in ${peakMonthName} with ${formatCompactHours(peakHours)}.`

  const rhythmTiles = rhythm ? buildRhythmTiles(rhythm) : []

  return (
    <div className="space-y-6">
      {rhythmTiles.length > 0 && (
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {rhythmTiles.map((tile) => (
            <div
              key={tile.id}
              className="rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3.5"
            >
              <dt className="text-xs font-medium uppercase tracking-[0.16em] text-fog">
                {tile.label}
              </dt>
              <dd
                className={`mt-1.5 font-display text-lg font-bold leading-snug sm:text-xl ${TONE_CLASSES[tile.tone]}`}
              >
                {tile.value}
              </dd>
              {tile.detail && <p className="mt-0.5 text-xs text-fog">{tile.detail}</p>}
            </div>
          ))}
        </dl>
      )}

      <div className="rounded-2xl border border-white/10 bg-white/[0.02] p-4 sm:p-5">
        <div role="img" aria-label={chartLabel} className="h-[260px] w-full sm:h-[280px]">
          <div aria-hidden="true" className="h-full w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={rows}
                margin={{ left: -8, right: 8, top: 12, bottom: 4 }}
                barCategoryGap="22%"
              >
                <defs>
                  <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#ff3d81" />
                    <stop offset="100%" stopColor="#47e6ff" />
                  </linearGradient>
                </defs>
                <CartesianGrid stroke="rgba(255,255,255,0.06)" vertical={false} />
                <XAxis
                  dataKey="label"
                  stroke="#9aa3b5"
                  tickLine={false}
                  axisLine={false}
                  fontSize={12}
                  interval={0}
                />
                <YAxis
                  tickFormatter={(v) => `${v}h`}
                  stroke="#9aa3b5"
                  tickLine={false}
                  axisLine={false}
                  fontSize={12}
                  width={44}
                />
                <Tooltip
                  cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                  contentStyle={{
                    background: '#12151c',
                    border: '1px solid rgba(255,255,255,0.1)',
                    borderRadius: 12,
                    color: '#f2efe6',
                  }}
                  labelFormatter={(_label, payload) => {
                    const entry = payload?.[0]?.payload as MonthlyRow | undefined
                    return entry ? `${entry.fullMonth} ${resolvedYear}` : String(_label ?? '')
                  }}
                  formatter={(value, _name, item) => {
                    const hours = Number(value ?? 0)
                    const listens = (item?.payload as MonthlyRow | undefined)?.listen_count ?? 0
                    return [`${formatCompactHours(hours)} · ${formatListens(listens)}`, 'Listening']
                  }}
                />
                <Bar
                  dataKey="hours"
                  radius={[8, 8, 2, 2]}
                  maxBarSize={36}
                  isAnimationActive={!prefersReducedMotion}
                >
                  {rows.map((row) => {
                    const isPeak = peakMonthKey !== null && row.month === peakMonthKey
                    const fill = isPeak
                      ? '#d6ff3c'
                      : row.hours > 0
                        ? `url(#${gradientId})`
                        : 'rgba(255,255,255,0.1)'
                    return <Cell key={row.month} fill={fill} />
                  })}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <table className="sr-only">
          <caption>Monthly listening hours and listen counts for {resolvedYear}</caption>
          <thead>
            <tr>
              <th scope="col">Month</th>
              <th scope="col">Hours</th>
              <th scope="col">Listens</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <tr key={row.month}>
                <th scope="row">{row.fullMonth}</th>
                <td>{formatCompactHours(row.hours)}</td>
                <td>{formatListens(row.listen_count)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
