import type { CitizenEvidenceInput } from '@/types'

export interface SelectedPhoto {
  id: string
  file: File
  previewUrl: string
}

/** Read one file as the base64 payload the submission endpoint expects. */
export function readFileAsBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error(`could not read ${file.name}`))
    reader.onload = () => {
      const result = reader.result
      if (typeof result !== 'string') {
        reject(new Error(`could not read ${file.name}`))
        return
      }
      const comma = result.indexOf(',')
      resolve(comma === -1 ? result : result.slice(comma + 1))
    }
    reader.readAsDataURL(file)
  })
}

/** Build the request payload from the selected photos. */
export async function toEvidencePayload(photos: SelectedPhoto[]): Promise<CitizenEvidenceInput[]> {
  return Promise.all(
    photos.map(async (photo) => ({
      file_name: photo.file.name,
      content_base64: await readFileAsBase64(photo.file),
      content_type: photo.file.type || null,
    })),
  )
}
