"""Bound multipart uploads before FastAPI materializes UploadFile parameters."""
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import HTTPException, Request, Response
from fastapi.routing import APIRoute
from starlette.formparsers import MultiPartException, MultiPartParser

MAX_UPLOAD_BYTES = 25 * 1024 * 1024


class UploadTooLarge(MultiPartException):
    pass


class TooManyUploads(MultiPartException):
    pass


class _LimitedParser(MultiPartParser):
    file_limit: int = 5
    part_bytes: int = 0

    def on_part_begin(self) -> None:
        super().on_part_begin()
        self.part_bytes = 0

    def on_headers_finished(self) -> None:
        super().on_headers_finished()
        if self._current_files > self.file_limit:
            raise TooManyUploads("Слишком много файлов")

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.part_bytes += end - start
        if self._current_part.file is not None and self.part_bytes > MAX_UPLOAD_BYTES:
            raise UploadTooLarge("Размер файла превышает 25 MiB")
        super().on_part_data(data, start, end)


class LimitedUploadRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()
        file_limit = 1 if self.path.endswith("/parse") else 5

        async def limited(request: Request) -> Response:
            if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
                return await handler(request)

            async def bounded_stream() -> AsyncIterator[bytes]:
                total = 0
                async for chunk in request.stream():
                    total += len(chunk)
                    # Also bound multipart headers, unused fields and framing.
                    if total > file_limit * MAX_UPLOAD_BYTES + 1024 * 1024:
                        raise UploadTooLarge("Размер запроса превышает допустимый предел")
                    yield chunk

            parser = _LimitedParser(request.headers, bounded_stream())
            parser.file_limit = file_limit
            try:
                # FastAPI reads the cached form on the same Request instance.
                request._form = await parser.parse()
                return await handler(request)
            except UploadTooLarge as exc:
                raise HTTPException(status_code=413, detail="Размер файла или запроса превышает лимит (25 MiB на файл)") from exc
            except TooManyUploads as exc:
                raise HTTPException(status_code=422, detail=f"Допустимо не более {file_limit} файлов") from exc
            except MultiPartException as exc:
                raise HTTPException(status_code=400, detail="Некорректная multipart-форма") from exc
            finally:
                # Starlette normally closes these on MultiPartException only.
                # Close them on every path, including cancellation and validation errors.
                for stream in parser._files_to_close_on_error:
                    stream.close()

        return limited
