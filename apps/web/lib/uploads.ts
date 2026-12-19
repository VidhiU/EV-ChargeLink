export const sampleFileLimit = 2 * 1024 * 1024;
export const sampleFileLimitLabel = "2 MB";
export const sampleBatchFileLimit = 8 * 1024 * 1024;

export function sampleFileError(form: FormData): string | undefined {
  let total = 0;
  for (const item of form.values()) {
    if (!(item instanceof File)) continue;
    if (item.size > sampleFileLimit) return `${item.name} exceeds the ${sampleFileLimitLabel} limit. Choose a smaller file.`;
    total += item.size;
  }
  if (total > sampleBatchFileLimit) return "Use sample files totaling no more than 8 MB per submission.";
}
