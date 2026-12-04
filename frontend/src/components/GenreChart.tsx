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
  const data = genres.map((g) => ({
    genre: g.genre,
    share: Math.round(g.share * 1000) / 10,
  }))

  if (!data.length) {
    return <p className="text-fog">No genre tags yet — run ingest with MusicBrainz / Gemini or fixtures.</p>
  }

  return (
    <div className="h-[28rem] w-full sm:h-[32rem]">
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
            width={120}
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
            formatter={(value) => [`${value}%`, 'Share']}
          />
          <Bar dataKey="share" fill="#d6ff3c" radius={[0, 8, 8, 0]} maxBarSize={22} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}
