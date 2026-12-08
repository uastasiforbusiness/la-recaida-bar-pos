#!/bin/sh
set -e

# admin_passwd es una opcion FileOnlyOption de Odoo: no se puede pasar por
# CLI. Se copia la configuracion a /tmp con permisos 600 y se agrega alli;
# el archivo fuente queda sin secretos.
umask 077
cp /etc/odoo/odoo.conf /tmp/odoo.conf
printf '\nadmin_passwd = %s\n' "${ADMIN_PASSWD}" >> /tmp/odoo.conf
chmod 600 /tmp/odoo.conf
export ODOO_RC=/tmp/odoo.conf

exec /entrypoint.sh "$@"
