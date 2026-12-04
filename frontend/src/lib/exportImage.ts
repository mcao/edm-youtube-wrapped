import { toPng } from 'html-to-image'
import { DEFAULT_WRAPPED_YEAR } from './format'

const EXPORT_PIXEL_RATIO = 3

export async function elementToPngBlob(node: HTMLElement): Promise<Blob> {
  // Capture from a detached clone so Framer Motion transforms / overflow
  // clipping in the dialog never affect the PNG.
  const clone = node.cloneNode(true) as HTMLElement
  clone.style.position = 'fixed'
  clone.style.left = '-10000px'
  clone.style.top = '0'
  clone.style.margin = '0'
  clone.style.transform = 'none'
  document.body.appendChild(clone)
  try {
    const dataUrl = await toPng(clone, {
      cacheBust: true,
      pixelRatio: EXPORT_PIXEL_RATIO,
      backgroundColor: '#0a0c10',
      // Syne / DM Sans are self-hosted via @fontsource so font inlining works offline.
      skipFonts: false,
      style: {
        transform: 'none',
      },
    })
    const res = await fetch(dataUrl)
    return res.blob()
  } finally {
    clone.remove()
  }
}

export async function downloadElementPng(node: HTMLElement, filename: string): Promise<void> {
  const blob = await elementToPngBlob(node)
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  URL.revokeObjectURL(url)
}

export function slideFilename(
  slideId: string,
  index: number,
  year: number = DEFAULT_WRAPPED_YEAR,
): string {
  const safe = slideId.replace(/[^a-z0-9-]+/gi, '-').toLowerCase()
  return `wrapped-${year}-${String(index + 1).padStart(2, '0')}-${safe}.png`
}
