(function () {
    function bindStayDates(form) {
        form.addEventListener("submit", function (event) {
            var checkIn = form.querySelector("[name='check_in_date']");
            var checkOut = form.querySelector("[name='check_out_date']");
            if (!checkIn || !checkOut || !checkIn.value || !checkOut.value) {
                return;
            }
            if (!(checkOut.value > checkIn.value)) {
                event.preventDefault();
                window.alert("Departure must be after arrival.");
            }
        });
    }

    function bindAmount(form) {
        form.addEventListener("submit", function (event) {
            var amount = form.querySelector("[name='amount']");
            if (!amount) {
                return;
            }
            var value = Number(amount.value);
            if (!(value > 0)) {
                event.preventDefault();
                window.alert("Amount must be greater than 0.");
            }
        });
    }

    function bindConfirm(form) {
        var message = form.getAttribute("data-confirm");
        if (!message) {
            return;
        }
        form.addEventListener("submit", function (event) {
            if (!window.confirm(message)) {
                event.preventDefault();
            }
        });
    }

    function markNav() {
        var path = window.location.pathname;
        var links = document.querySelectorAll(".rail nav a");
        var i;
        for (i = 0; i < links.length; i++) {
            var href = links[i].getAttribute("href");
            if (href && (path === href || (href !== "/" && path.indexOf(href) === 0))) {
                links[i].className = links[i].className + " is-on";
            }
        }
    }

    function bindDemoChips() {
        var chips = document.querySelectorAll("[data-fill-user]");
        var i;
        for (i = 0; i < chips.length; i++) {
            chips[i].addEventListener("click", function () {
                var user = document.querySelector("input[name='username']");
                var pass = document.querySelector("input[name='password']");
                if (user) {
                    user.value = this.getAttribute("data-fill-user");
                }
                if (pass) {
                    pass.value = this.getAttribute("data-fill-pass");
                }
                if (user) {
                    user.focus();
                }
            });
        }
    }

    function bindTableFilter() {
        var input = document.querySelector("[data-filter-table]");
        if (!input) {
            return;
        }
        var table = document.querySelector(input.getAttribute("data-filter-table"));
        if (!table) {
            return;
        }
        input.addEventListener("input", function () {
            var q = input.value.toLowerCase();
            var rows = table.querySelectorAll("tbody tr");
            var i;
            for (i = 0; i < rows.length; i++) {
                var text = rows[i].innerText.toLowerCase();
                rows[i].style.display = text.indexOf(q) >= 0 ? "" : "none";
            }
        });
    }

    function tickClock() {
        var el = document.querySelector("[data-clock]");
        if (!el) {
            return;
        }
        function pad(n) {
            return n < 10 ? "0" + n : String(n);
        }
        function draw() {
            var now = new Date();
            el.textContent = pad(now.getHours()) + ":" + pad(now.getMinutes()) + "  ·  desk time";
        }
        draw();
        window.setInterval(draw, 30000);
    }

    document.addEventListener("DOMContentLoaded", function () {
        var forms = document.getElementsByTagName("form");
        var i;
        for (i = 0; i < forms.length; i++) {
            bindStayDates(forms[i]);
            bindAmount(forms[i]);
            bindConfirm(forms[i]);
        }
        markNav();
        bindDemoChips();
        bindTableFilter();
        tickClock();
    });
})();
