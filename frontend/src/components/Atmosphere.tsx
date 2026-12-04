export function Atmosphere() {
  return (
    <div aria-hidden="true" className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="absolute inset-0 bg-[radial-gradient(120%_80%_at_10%_-10%,#1a2233_0%,transparent_55%),radial-gradient(90%_70%_at_90%_10%,#2a1a16_0%,transparent_50%),radial-gradient(70%_60%_at_50%_100%,#12241f_0%,#0a0c10_70%)]" />
      <div className="atmosphere-drift-slow motion-safe:will-change-transform absolute -left-24 top-24 h-72 w-72 rounded-full bg-[radial-gradient(circle,rgba(214,255,60,0.18),transparent_70%)] blur-2xl" />
      <div className="atmosphere-drift-reverse motion-safe:will-change-transform absolute right-[-4rem] top-[28%] h-80 w-80 rounded-full bg-[radial-gradient(circle,rgba(255,107,74,0.16),transparent_70%)] blur-2xl" />
      <div className="atmosphere-drift-slower motion-safe:will-change-transform absolute bottom-[-6rem] left-1/3 h-96 w-96 rounded-full bg-[radial-gradient(circle,rgba(61,255,232,0.1),transparent_70%)] blur-3xl" />
      <div
        className="absolute inset-0 opacity-[0.07] mix-blend-overlay"
        style={{
          backgroundImage:
            'url("data:image/svg+xml,%3Csvg viewBox=\'0 0 200 200\' xmlns=\'http://www.w3.org/2000/svg\'%3E%3Cfilter id=\'n\'%3E%3CfeTurbulence type=\'fractalNoise\' baseFrequency=\'0.85\' numOctaves=\'4\' stitchTiles=\'stitch\'/%3E%3C/filter%3E%3Crect width=\'100%25\' height=\'100%25\' filter=\'url(%23n)\'/%3E%3C/svg%3E")',
        }}
      />
    </div>
  )
}
