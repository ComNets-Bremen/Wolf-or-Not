# API

Base address: `https://<server-address>/api/v1`. All answers are JSON, except for the
original images.

| Request                       | Right  | Result                                      |
| ----------------------------- | ------ | ------------------------------------------- |
| `GET /datasets`               | any    | Datasets of the key and its rights          |
| `GET /images`                 | read   | Images with their votes, page by page       |
| `GET /images/<uuid>/original` | read   | The unchanged file                          |
| `POST /datasets/<id>/images`  | write  | Upload one image                            |
| `DELETE /images/<uuid>`       | delete | Delete the image, its file and its votes    |

## Create a key

1. Open *Api keys* in the admin interface and add a key.
2. Add the datasets and select the rights for each one: read, upload, delete. *Read all
   datasets* allows to read all of them, including inactive and future ones.
3. Copy the key from the yellow message after saving. It is not shown again.

A key can be deactivated and can have an expiry date. Keys from before version 0.3.0 do
not work here. They can still download original images from
`/simplelabel/original-img/<uuid>/`.

The examples use these variables:

```bash
URL="https://<server-address>/api/v1"
KEY="won_..."
```

## List the datasets

```bash
curl -sS -H "Authorization: Token $KEY" "$URL/datasets"
```

```json
{"datasets": [{"id": 1, "name": "review", "active": true, "max_polls": 100,
               "images": 250, "rights": ["read", "write"]}]}
```

## Upload an image

```bash
curl -sS -H "Authorization: Token $KEY" \
    -F "external_id=crop-1" -F "image=@crop-1.jpg" \
    "$URL/datasets/1/images"
```

```json
{"image_uuid": "c94e78b5-aed8-4a70-acdd-16dc9ce7e25a", "external_id": "crop-1"}
```

`external_id` is your own name for the image, up to 100 characters and unique within the
dataset. So, an upload can be repeated without creating copies:

| Status | Meaning                                                  |
| ------ | -------------------------------------------------------- |
| 201    | The image was stored                                     |
| 200    | The same file already exists with this `external_id`     |
| 409    | A different file already exists with this `external_id`  |

Images have to be JPEG or PNG with up to 10 MB and 50 megapixels. The server can have
other limits (`MAX_IMAGE_MB`, `MAX_IMAGE_MEGAPIXELS`).

If the dataset is active, everybody can see the image right after the upload. To check
the images first, use an inactive dataset and activate it later in the admin interface.

Upload all JPEG files of a directory, using the file names as `external_id`:

```bash
for f in crops/*.jpg; do
    curl -sS -H "Authorization: Token $KEY" \
        -F "external_id=$(basename "$f" .jpg)" -F "image=@$f" \
        -w " %{http_code}\n" "$URL/datasets/1/images"
done
```

## Get the votes

```bash
curl -sS -H "Authorization: Token $KEY" "$URL/images?dataset=1&min_polls=3"
```

| Parameter   | Meaning                                                          |
| ----------- | ---------------------------------------------------------------- |
| `dataset`   | Id of a dataset. Without it: all datasets which the key can read |
| `min_polls` | Only images with at least this number of votes                   |
| `limit`     | Images per page, 1 to 500, default 100                           |
| `cursor`    | Start of the next page, see below                                |

```json
{
  "classes": [{"class_name": "Wolf", "class_id": 1}, {"class_name": "Dog", "class_id": 2}],
  "properties": ["Hard to see"],
  "images": [{
    "image_name": "crop-1.jpg",
    "image_uuid": "c94e78b5-aed8-4a70-acdd-16dc9ce7e25a",
    "image_url": "<server-address>/simplelabel/img/c94e78b5-aed8-4a70-acdd-16dc9ce7e25a/",
    "image_dataset": "review",
    "image_original_name": "crop-1.jpg",
    "image_external_id": "crop-1",
    "polls": [{"class": "Wolf", "class_id": 1, "properties": ["Hard to see"]}],
    "relative_class_voting": {"1": 1.0}
  }],
  "next_cursor": null
}
```

`relative_class_voting` contains the share of the votes for each `class_id`.
`image_external_id` is `null` for images from the upload page.

If there are more images, `next_cursor` is not `null`. Repeat the request with this value
as `cursor`. This stores all votes in `votes.jsonl`, one image per line (requires `jq`):

```bash
cursor=""
while [ "$cursor" != "null" ]; do
    page=$(curl -sS --fail -H "Authorization: Token $KEY" \
        "$URL/images?limit=500&cursor=$cursor") || break
    printf '%s' "$page" | jq -c '.images[]'
    cursor=$(printf '%s' "$page" | jq -r '.next_cursor')
done > votes.jsonl
```

## Download an original image

```bash
curl -sS --fail -H "Authorization: Token $KEY" -o original.jpg \
    "$URL/images/<uuid>/original"
```

## Delete an image

This also deletes all votes on the image and cannot be undone. The status is 204.

```bash
curl -sS -X DELETE -H "Authorization: Token $KEY" -w "%{http_code}\n" "$URL/images/<uuid>"
```

## Errors

Errors have the form `{"error": "The key has no write access to this dataset"}`.

| Status | Meaning                                                                   |
| ------ | ------------------------------------------------------------------------- |
| 400    | Invalid parameter or image, see the message                               |
| 401    | The key is missing, wrong, deactivated or expired                         |
| 403    | The required right is missing, or the key is from before version 0.3.0    |
| 404    | Not found, or the key cannot read the dataset                             |
| 405    | Wrong method for this address                                             |
| 409    | Another image has the same `external_id`                                  |
| 413    | The file is too large                                                     |
| 415    | The upload is not `multipart/form-data`                                   |
