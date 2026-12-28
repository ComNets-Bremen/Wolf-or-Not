#!/bin/sh
set -e

echo "In entrypoint.sh"

# The service itself does not run as root. Data of older versions belongs to root.
if [ "$(id -u)" = "0" ]; then
    mkdir -p data static_production
    for dir in data static_production; do
        if [ -n "$(find "$dir" ! -user app -print -quit)" ]; then
            echo "Changing the owner of $dir"
            chown -R app:app "$dir"
        fi
    done
    export HOME=/tmp
    exec setpriv --reuid=app --regid=app --init-groups "$0" "$@"
fi

DB_FILE="data/db.sqlite3"

if [ ! -f "$DB_FILE" ]; then
    echo "Create DB"
    python manage.py migrate --noinput

    if [ "$DJANGO_SUPERUSER_USERNAME" ]; then
        echo "Create Superuser..."
        python manage.py createsuperuser \
            --noinput \
            --username "$DJANGO_SUPERUSER_USERNAME" \
            --email "$DJANGO_SUPERUSER_EMAIL" || true
    fi

else
    echo "Found db"
fi
echo "Sync db"
python manage.py migrate --noinput
python manage.py collectstatic --noinput
python manage.py cleanup

exec "$@"
