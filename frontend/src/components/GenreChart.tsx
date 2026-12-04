import { useReducedMotion } from 'framer-motion'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { GenreSlice } from '../lib/types'

export function GenreChart({ genres }: { genres: GenreSlice[] }) {
  const prefersReducedMotion = useReducedMotion()
  const data = genres.map((g) => ({
    genre: g.genre,
    share: Math.round(g.share * 1000) / 10,
  }))

  if (!data.length) {
    return <p className="text-fog">No genre tags yet — run ingest with MusicBrainz / Gemini or fixtures.</p>
  }

  const topSlices = data.slice(0, 3).map((d) => `${d.genre} at ${d.share}%`)
  const topSummary =
    topSlices.length === 1
      ? topSlices[0]
      : topSlices.length === 2
        ? `${topSlices[0]} and ${topSlices[1]}`
        : `${topSlices.slice(0, -1).join(', ')}, and ${topSlices[topSlices.length - 1]}`
  const chartLabel =
    data.length <= 3
      ? `Genre distribution bar chart: ${topSummary}.`
      : `Genre distribution bar chart across ${data.length} genres, led by ${topSummary}.`

  const chartHeight = Math.max(220, data.length * 40)

  return (
    <div>
      <div
        role="img"
        aria-label={chartLabel}
        className="w-full"
        style={{ height: chartHeight }}
      >
        <div aria-hidden="true" className="h-full w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart
              data={data}
              layout="vertical"
              margin={{ left: 8, right: 16, top: 8, bottom: 8 }}
              barCategoryGap={10}
            >
              <CartesianGrid stroke="rgba(255,255,255,0.06)" horizontal={false} />
              <XAxis
                type="number"
                tickFormatter={(v) => `${v}%`}
                stroke="#9aa3b5"
                tickLine={false}
                axisLine={false}
                fontSize={12}
              />
              <YAxis
                type="category"
                dataKey="genre"
                width={148}
                stroke="#9aa3b5"
                tickLine={false}
                axisLine={false}
                fontSize={12}
                interval={0}
              />
              <Tooltip
                cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                contentStyle={{
                  background: '#12151c',
                  border: '1px solid rgba(255,255,255,0.1)',
                  borderRadius: 12,
                  color: '#f2efe6',
                }}
                formatter={(value) => [`${value ?? 0}%`, 'Share']}
              />
              <Bar
                dataKey="share"
                fill="#d6ff3c"
                radius={[0, 8, 8, 0]}
                maxBarSize={22}
                isAnimationActive={!prefersReducedMotion}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <table className="sr-only">
        <caption>Top genres by listening share</caption>
        <thead>
          <tr>
            <th scope="col">Genre</th>
            <th scope="col">Share</th>
          </tr>
        </thead>
        <tbody>
          {data.map((row) => (
            <tr key={row.genre}>
              <th scope="row">{row.genre}</th>
              <td>{row.share}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
