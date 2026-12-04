export function Atmosphere() {
  return (
    <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="absolute inset-0 bg-[radial-gradient(120%_80%_at_10%_-10%,#1a2233_0%,transparent_55%),radial-gradient(90%_70%_at_90%_10%,#2a1a16_0%,transparent_50%),radial-gradient(70%_60%_at_50%_100%,#12241f_0%,#0a0c10_70%)]" />
      <div className="absolute -left-24 top-24 h-72 w-72 rounded-full bg-[radial-gradient(circle,rgba(214,255,60,0.18),transparent_70%)] blur-2xl animate-[drift_18s_ease-in-out_infinite]" />
      <div className="absolute right-[-4rem] top-[28%] h-80 w-80 rounded-full bg-[radial-gradient(circle,rgba(255,107,74,0.16),transparent_70%)] blur-2xl animate-[drift_22s_ease-in-out_infinite_reverse]" />
      <div className="absolute bottom-[-6rem] left-1/3 h-96 w-96 rounded-full bg-[radial-gradient(circle,rgba(61,255,232,0.1),transparent_70%)] blur-3xl animate-[drift_26s_ease-in-out_infinite]" />
      <div
        className="absolute inset-0 opacity-[0.07] mix-blend-overlay"
        style={{
          backgroundImage:
            'url("data:image/svg+xml,%3Csvg viewBox=\'0 0 200 200\' xmlns=\'http://www.w3.org/2000/svg\'%3E%3Cfilter id=\'n\'%3E%3CfeTurbulence type=\'fractalNoise\' baseFrequency=\'0.85\' numOctaves=\'4\' stitchTiles=\'stitch\'/%3E%3C/filter%3E%3Crect width=\'100%25\' height=\'100%25\' filter=\'url(%23n)\'/%3E%3C/svg%3E")',
        }}
      />
      <style>{`
        @keyframes drift {
          0%, 100% { transform: translate3d(0, 0, 0) scale(1); }
          50% { transform: translate3d(24px, -18px, 0) scale(1.08); }
        }
      `}</style>
    </div>
  )
}
