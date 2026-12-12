/** @odoo-module **/
/*
 * La Recaída Bar — pantalla de NIP del POS.
 *
 * 1) pos_hr solo procesa "Enter" cuando `pos.login` es true; al recargar
 *    la página el campo queda inerte. Se añade envío por Enter propio.
 * 2) En una tablet no hay tecla Enter: se inyecta un botón táctil
 *    (ámbar) junto al campo para desbloquear.
 * 3) Con pos_hr la tarjeta intermedia «Desbloquear caja registradora»
 *    sobra: se abre el PIN directo al montar la pantalla.
 */

import { patch } from "@web/core/utils/patch";
import { useListener, onMounted, onWillUnmount } from "@odoo/owl";
import { LoginScreen } from "@point_of_sale/app/screens/login_screen/login_screen";

function buildSubmitButton(env) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn btn-primary px-4 lr-pin-submit";
    btn.setAttribute("aria-label", "Desbloquear terminal");
    btn.innerHTML = '<i class="oi oi-filled" data-icon="check" aria-hidden="true"></i>';
    btn.addEventListener("click", (ev) => {
        ev.preventDefault();
        const pin = env.state && env.state.pin;
        if (pin) {
            env.pos.selectCashier(pin, true);
        }
    });
    return btn;
}

function injectButton(env) {
    if (!env.pos.login) {
        return;
    }
    const bars = document.querySelectorAll(".pos .login-overlay .screen-login > .d-flex");
    for (const bar of bars) {
        if (!bar.querySelector("input.form-control") || bar.querySelector(".lr-pin-submit")) {
            continue;
        }
        bar.appendChild(buildSubmitButton(env));
    }
}

patch(LoginScreen.prototype, {
    setup() {
        super.setup(...arguments);

        if (!this.pos.config.module_pos_hr || !this.state) {
            return;
        }

        // PIN directo: pos_hr muestra el campo solo con pos.login, que su
        // patch activa en openRegister(). Llamarlo aqui (setup, antes del
        // primer render) evita el clic a la tarjeta intermedia.
        this.openRegister();

        // Envío por Enter aunque `pos.login` no esté activo.
        useListener(window, "keypress", async (ev) => {
            if (ev.key !== "Enter" || !this.state.pin || this.pos.login) {
                return;
            }
            await this.pos.selectCashier(this.state.pin, true);
        });

        // Botón táctil: se reinyecta si OWL vuelve a pintar la barra.
        let observer = null;
        let disposed = false;
        onWillUnmount(() => {
            disposed = true;
            if (observer) {
                observer.disconnect();
                observer = null;
            }
        });
        onMounted(() => {
            if (disposed) {
                return;
            }
            injectButton(this);
            // Observar solo el contenedor estable que aloja el campo NIP:
            // nunca todo el body (trabajo innecesario en el DOM del POS).
            let tries = 0;
            const armObserver = () => {
                const target =
                    document.querySelector(".pos .login-overlay .screen-login") ||
                    document.querySelector(".pos .login-overlay");
                if (disposed) {
                    return;
                }
                if (!target) {
                    // Sin contenedor aún: reintentar un número acotado de
                    // frames; sin respaldo global en ningún caso.
                    if (tries++ < 30) {
                        requestAnimationFrame(armObserver);
                    }
                    return;
                }
                observer = new MutationObserver(() => injectButton(this));
                observer.observe(target, { childList: true, subtree: true });
            };
            armObserver();
        });
    },
});
