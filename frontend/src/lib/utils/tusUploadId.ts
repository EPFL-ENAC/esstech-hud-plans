import { tusEndpoint } from 'src/boot/api';

export const TUS_UPLOAD_ID_HEADER = 'X-HUD-Upload-ID';

export function normalizeTusUploadId(id: string): string | null {
    if (!/^(?:[\da-f]{32}|[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12})$/i.test(id)) {
        return null;
    }

    const hex = id.replaceAll('-', '').toLowerCase();
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function tusUploadIdFromUrl(url: string | null): string | null {
    if (url === null) return null;
    try {
        const { pathname } = new URL(url);
        return normalizeTusUploadId(pathname.split('/').at(-1) ?? '');
    } catch {
        return null;
    }
}

export function tusUploadUrl(uploadId: string): string {
    return new URL(uploadId.replaceAll('-', ''), tusCreationUrl()).href;
}

export function tusCreationUrl(): string {
    return new URL(tusEndpoint, globalThis.location?.href).href;
}

export function requireTusUploadLocation(
    location: string | null | undefined,
    expectedId: string,
    baseUrl?: string,
): string {
    if (!location) throw new Error('Upload has no location ID');
    const url = new URL(location, baseUrl).href;
    const uploadId = tusUploadIdFromUrl(url);
    if (uploadId === null) throw new Error('Upload has no location ID');
    if (uploadId !== expectedId) throw new Error('Upload location does not match the requested ID');
    return url;
}
