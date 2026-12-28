# Changelog

## 0.3.1 - 2026-12-28

### Added

- Description of the API with examples in API.md.

## 0.3.0 - 2026-12-28

### Added

- API to list datasets, read images with votes, upload and delete images, see README.md.
- API keys have separate rights to read, write and delete for each dataset. A key can also
  read all datasets.

### Changed

- New API keys have no access until datasets are added. Existing keys can still download
  all original images, but not use the API.
- The download contains `image_external_id`.

## 0.2.0 - 2026-12-28

This version closes several security issues. Create a backup of the data directory
before the update: The database migration cannot be reverted.

### Changed

- Every browser session can vote once for an image. A vote requires the page which
  showed the image. The number of votes per address is limited.
- Votes for inactive datasets, hidden classes and images with sufficient votes are not
  accepted.
- Upload and download require a permission. Existing active users get both.
- Uploads are limited to JPEG and PNG, 10 MB and 50 megapixels, see `MAX_IMAGE_MB` and
  `MAX_IMAGE_MEGAPIXELS`. All files are decoded before they are stored. If one is invalid, none of the request is stored.
- API keys are stored as hash and shown only once. Existing keys remain valid. New keys
  can be deactivated and can expire. The unused level was removed.
- An invalid API key results in the status 401 instead of 402.
- Images of inactive datasets are only available for users and API keys.
- Private addresses are not accepted as host name any more, see `ALLOWED_CIDR_NETS`.
- `image-downloader.py` requires `--server` together with `--token` and only uses HTTPS.
- The Docker container does not run as root and does not contain the file `.env`.

### Added

- Admin actions to delete all votes of the same address or browser session.
- The IP address is removed from votes after 30 days, a keyed hash remains.
- Limit for failed logins, secure cookies, HSTS and a Content Security Policy.
- Tests.

### Fixed

- The download failed if a class with votes was deleted or if there were no images.
- Invalid requests to the poll page resulted in the error 500.
- The upload page did not show errors.
- The selection of images failed with `POLL_USE_BETAVARIATE = False`.
