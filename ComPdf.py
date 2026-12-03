import os
import shutil
import tempfile
from PyPDF2 import PdfReader, PdfWriter


class PdfSizeError(ValueError):
    """Raised when a PDF cannot be brought to the requested size without corrupting it."""


def process_pdf(input_pdf, size_mb, output_pdf):
    if size_mb <= 0:
        raise PdfSizeError('Target size must be greater than 0 MB.')

    target_size = int(size_mb * 1024 * 1024)

    def get_size(path):
        return os.path.getsize(path)

    def compress_pdf(input_path, output_path):
        """Compress PDF by removing unnecessary elements.

        Returns None on success, or the error message if compression failed
        (in which case the input is copied unchanged).
        """
        try:
            reader = PdfReader(input_path)
            writer = PdfWriter()

            # Copy all pages with compression
            for page in reader.pages:
                page.compress_content_streams()
                writer.add_page(page)

            # Remove metadata to save space
            writer.add_metadata({})

            with open(output_path, 'wb') as output_file:
                writer.write(output_file)
            return None
        except Exception as e:
            print(f'Compression warning: {e}')
            shutil.copy(input_path, output_path)
            return str(e)

    def pad_to_target(path, target_bytes, compression_error):
        with open(path, 'rb') as f:
            data = f.read()
        size = len(data)

        if size < target_bytes:
            # Append a PDF comment after %%EOF: '\n% ' (3 bytes) + padding zeros
            padding_needed = target_bytes - size

            if padding_needed >= 3:
                padding = b'\n% ' + b'0' * (padding_needed - 3)
            else:
                padding = b' ' * padding_needed

            with open(output_pdf, 'wb') as f:
                f.write(data)
                f.write(padding)
            print(f'✅ Padded to exactly {get_size(output_pdf) / (1024*1024):.2f} MB')

        elif size > target_bytes:
            # Only trailing bytes after the last %%EOF can be removed safely
            eof_index = data.rfind(b'%%EOF')

            if eof_index == -1 or eof_index + 5 > target_bytes:
                message = (
                    f'The PDF is {size / (1024*1024):.2f} MB after compression, which is larger '
                    f'than the {target_bytes / (1024*1024):.2f} MB target. Trimming it would '
                    f'corrupt the file. Choose a larger target size.'
                )
                if compression_error:
                    message += f' (Compression failed: {compression_error})'
                raise PdfSizeError(message)

            trimmed = data[:eof_index + 5]  # Include %%EOF
            remaining = target_bytes - len(trimmed)

            with open(output_pdf, 'wb') as f:
                f.write(trimmed)
                if remaining > 0:
                    f.write(b'\n' * remaining)

            print(f'✅ Trimmed to exactly {get_size(output_pdf) / (1024*1024):.2f} MB')
        else:
            shutil.copy(path, output_pdf)
            print('✅ Already exactly the target size')

    # Per-run temp file so concurrent runs never share an intermediate file
    fd, compressed_pdf = tempfile.mkstemp(suffix='.pdf', prefix='compressed_')
    os.close(fd)
    try:
        # Step 1: compress
        print('🔧 Compressing...')
        compression_error = compress_pdf(input_pdf, compressed_pdf)
        print(f'   Compressed size: {get_size(compressed_pdf) / (1024*1024):.2f} MB')

        # Step 2: adjust to exact target
        pad_to_target(compressed_pdf, target_size, compression_error)
    finally:
        os.remove(compressed_pdf)

    final_size = get_size(output_pdf)
    print(f'🎯 Done → {output_pdf}')
    print(f'   Final size: {final_size / (1024*1024):.6f} MB')
    print(f'   Exact bytes: {final_size:,} bytes')
    print(f'   Target bytes: {target_size:,} bytes')
    print(f'   Difference: {final_size - target_size} bytes')

    return output_pdf
