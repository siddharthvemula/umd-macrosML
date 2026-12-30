// Makes a plate photo smaller in the browser before it's uploaded. Vercel refuses uploads
// over 4.5 MB and its free photo storage is 1 GB, while a phone photo can be 3-10 MB.
// The photo model only looks at 224-pixel squares, so it doesn't need the full size.
// Used by components/PhotoLogView.jsx.

// The longer side of an uploaded photo, in pixels.
export const MAX_SIDE = 1600
const JPEG_QUALITY = 0.9

/**
 * Works out the size a photo should be shrunk to, keeping its shape.
 *
 * @param {number} width
 * @param {number} height
 * @returns {{width: number, height: number}|null} null if it's already small enough.
 * @example shrunkSize(4000, 3000)  // -> { width: 1600, height: 1200 }
 */
export function shrunkSize(width, height) {
  const scale = MAX_SIDE / Math.max(width, height)
  if (scale >= 1) return null
  return { width: Math.round(width * scale), height: Math.round(height * scale) }
}

/**
 * Returns a smaller JPEG copy of a photo, or the original if it's small or can't be read.
 *
 * @param {File} photo - What the camera or file picker gave us.
 * @returns {Promise<File|Blob>}
 * @example await shrinkPhoto(fourMegabytePhoto)  // -> a Blob of roughly 400 KB
 */
export async function shrinkPhoto(photo) {
  try {
    // "from-image" turns the photo the right way up, since the copy loses the phone's "turn me" tag.
    const image = await createImageBitmap(photo, { imageOrientation: 'from-image' })
    const size = shrunkSize(image.width, image.height)
    if (!size) return photo
    const canvas = document.createElement('canvas')
    Object.assign(canvas, size)
    canvas.getContext('2d').drawImage(image, 0, 0, size.width, size.height)
    image.close()
    const smaller = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', JPEG_QUALITY))
    return smaller ?? photo
  } catch {
    // e.g. a file that isn't an image: send it as it is, and the server explains what's wrong.
    return photo
  }
}
