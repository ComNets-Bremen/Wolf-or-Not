Wolf or Not - A web service for labeling tons of images
=======================================================

This is the repository for the *Wolf or Not* project. This project is developed by
the department of sustainable communication networks, University of Bremen,
Germany.

- [comnets-bremen.de](https://comnets-bremen.de/)
- [ComNets @Youtube](https://www.youtube.com/comnetsbremen)


What is this App doing?
=======================

For nowadays computer vision, training data is required. Depending on the
scenario, the labeling of the data requires a lot of time. *Wolf or Not*
automatically detects changes in time-series images and shows a simple dialog
to the user: What is visible on the image.

Using this kind of citizen science leads to a suitable number of labeled
images.

Requirements
============

The main requirements are

* Django
* Pillow
* numpy

The dependencies are managed using [uv]{https://docs.astral.sh/uv}.
Details can be found in the [pyproject.toml](pyproject.toml).

You can install the dependencies using `uv sync`.

How to set it up?
=================

The installation is quite easy:

1) Clone this repository:
`git clone git@github.com:ComNets-Bremen/Wolf-or-Not.git`

2) Create basic database structure:
`python3 manage.py migrate`

3) Create a superuser:
`python3 manage.py createsuperuser`

4) Start testserver (set `DEBUG=True`, as the login requires HTTPS otherwise):
`python3 manage.py runserver`

5) System should now be up and running on your [localhost on port 8000](http://127.0.0.1:8000)

6) Go to the backend: Admin -> Login using the credentials set before

7) The following models are available:

  * Api keys: The keys for the remote tools like the automatic downloader
  * Classes: The classes the user can click on
  * Datasets: Names to group the uploaded images. At least one should be
configured here
  * Images: The images. Upload should be done via the admin -> upload images
menu on the main page. This item is only available if you are logged in and not
from the backend
  * Polls: The votes the users did
  * Properties: The additional properties for the system can be configured here.

Docker?
=======

This repository contains everything to run a docker container:

- Rename the `example-.env` to `.env` and adapt it to your needs
- `docker compose build`
- `docker compose up`

Should be sufficient to bring the container up. For real world applications,
you should consider running this container behind a reverse proxy like [Caddy](https://caddyserver.com/docs/quick-starts/reverse-proxy) or [traefik](https://traefik.io/traefik).


Security
========

Before using this code on a public server, you should make yourself familiar
with some potential security considerations:

- Run it behind a reverse proxy with HTTPS and do not make port 8000 available to
  others. `TRUSTED_PROXY_COUNT` has to be the number of your proxies, as the limits
  for votes and logins depend on the address of the user.
- Limit the size of requests in the reverse proxy, too. For Caddy:
  `request_body { max_size 270MB }`
- Images can have up to 10 MB and 50 megapixels. Change it with `MAX_IMAGE_MB` and
  `MAX_IMAGE_MEGAPIXELS` in `.env` and restart the service. A request can have 26 times
  the size of an image, so adapt the limit of the reverse proxy, too.
- Users need the permissions *Can upload images on the website* and *Can download
  the results on the website*. Set them in the admin interface.
- Every browser session can vote once for each image. This does not stop somebody who
  deletes the cookies. To remove such votes, open *Polls* in the admin interface, search
  for the IP address or select a vote, and use one of the actions *Delete ALL votes of
  the same ...*.
- The IP address of a vote is removed after 30 days (`IP_RETENTION_DAYS`). A keyed hash
  remains, so that the votes of one address can still be found. The key is stored in
  `data/source.key`. Include it in your backup and never change it.
- Maybe running the system on an isolated server is a good idea?
- Anyhow, we will not take any responsibility for the code and the project.


Downloading images
==================

The original images can be downloaded using a separate URL by either
authenticated users (in the browser) or via a call with an authentication token:

`curl https://<server-address>/simplelabel/original-img/<image_UUID>/ -H 'Authorization: Token aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'`

The token is an API key with read access to the dataset, see below.

API
===

Programs can use the API with an API key. Create it in the admin interface under *Api
keys*. The key is only shown once after saving, as the server only stores its hash.

A key has no access at first. Add the datasets and select for each one if the key can
read images and votes, upload images, or delete images together with their votes. *Read
all datasets* also includes inactive and future ones. A key can be deactivated or expire.
Keys from before version 0.3.0 can only download original images using the URL above.

Images of an active dataset are shown to everybody right after the upload. To check them
first, upload them to an inactive dataset and activate it later.

| Request                                | Access | Result                                     |
| -------------------------------------- | ------ | ------------------------------------------ |
| `GET /api/v1/datasets`                 | any    | Datasets of the key and its rights         |
| `GET /api/v1/images`                   | read   | Images with their votes, page by page      |
| `GET /api/v1/images/<uuid>/original`   | read   | The unchanged file                         |
| `POST /api/v1/datasets/<id>/images`    | write  | Upload one image                           |
| `DELETE /api/v1/images/<uuid>`         | delete | Deletes the image, its file and its votes  |

```
curl -H "Authorization: Token $KEY" "https://<server-address>/api/v1/images?dataset=1&min_polls=3"
curl -H "Authorization: Token $KEY" -F external_id=crop-1 -F image=@crop.jpg \
    https://<server-address>/api/v1/datasets/1/images
```

- `GET /api/v1/images` accepts `dataset`, `min_polls`, `limit` (100, at most 500) and
  `cursor`. Repeat the request with `cursor` set to `next_cursor` until this is `null`.
- `external_id` is your own name of the image and unique within the dataset. Repeating an
  upload is safe: The status is 201 for a new image, 200 if the same image exists and 409
  if there is a different one with this id.
- Images have to be JPEG or PNG and follow the same limits as on the upload page.
- Errors have the form `{"error": "..."}`. Datasets which the key cannot read result in
  404, a missing right for a readable dataset in 403.

Running on a real webserver
===========================

The testserver should never be use in production environments. The [Django
documentation](https://docs.djangoproject.com/en/6.0/howto/deployment/wsgi/modwsgi/)
explains how to set up django using `mod_wsgi` on an apache webserver.

You should also find everything to deploy this tool using docker compose.

**Security notice** Please make sure you set your own key as mentioned in the
security sections of this document.

Publications
============

- *Jens Dede and Anna Förster*: **Animals in the Wild: Using Crowdsourcing to enhance the labelling of Camera Trap Images**, 2nd DISCOLI Workshop on DIStributed COLlective Intelligence (DISCOLI 2023), Pafos, Cyprus, June 19-21, 2023

License
=======

Jens Dede, Sustainable Communication Networks, University of Bremen, jd@comnets.uni-bremen.de, 2026

This code is licensed under the GPLv3. You can find it [here](LICENSE).

Acknowledgements
================

* ..
