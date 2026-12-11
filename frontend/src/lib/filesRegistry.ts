export class FilesRegistry {
    async save(ownerId: string, fileId: string, file: File): Promise<void> {
        await this.transaction('readwrite', (store) => store.put(file, [ownerId, fileId]));
    }

    async get(ownerId: string, fileId: string): Promise<File | null> {
        const file = await this.transaction<File | undefined>('readonly', (store) =>
            store.get([ownerId, fileId]),
        );
        return file ?? null;
    }

    async remove(ownerId: string, fileId: string): Promise<void> {
        await this.transaction('readwrite', (store) => store.delete([ownerId, fileId]));
    }

    async removeForOwner(ownerId: string): Promise<void> {
        const keys = IDBKeyRange.bound([ownerId], [ownerId, []]);
        await this.transaction('readwrite', (store) => store.delete(keys));
    }

    private open(): Promise<IDBDatabase> {
        return new Promise((resolve, reject) => {
            const request = indexedDB.open('hud-files', 1);
            let blocked = false;

            request.onupgradeneeded = () => request.result.createObjectStore('files');
            request.onsuccess = () => {
                if (blocked) request.result.close();
                else resolve(request.result);
            };
            request.onerror = () => {
                reject(request.error ?? new Error('Could not open the files registry.'));
            };
            request.onblocked = () => {
                blocked = true;
                reject(new Error('The files registry is blocked by another window.'));
            };
        });
    }

    private async transaction<T>(
        mode: IDBTransactionMode,
        operation: (store: IDBObjectStore) => IDBRequest<T>,
    ): Promise<T> {
        const database = await this.open();
        try {
            return await new Promise<T>((resolve, reject) => {
                const transaction = database.transaction('files', mode);
                const request = operation(transaction.objectStore('files'));
                // Request success alone does not mean a write was committed.
                transaction.oncomplete = () => resolve(request.result);
                transaction.onabort = () => {
                    reject(transaction.error ?? new Error('Files registry transaction failed.'));
                };
            });
        } finally {
            database.close();
        }
    }
}
