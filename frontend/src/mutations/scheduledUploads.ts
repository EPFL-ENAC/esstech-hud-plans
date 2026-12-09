import { useMutation } from '@pinia/colada';
import { useUploadManager } from 'src/stores/uploadManager';

export function useScheduleUploadMutation() {
    const uploadManager = useUploadManager();

    return useMutation<string, File, unknown>({
        mutation: (file) => uploadManager.scheduleUpload(file),
    });
}
