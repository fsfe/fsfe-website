 /*
 * SPDX-License-Identifier: GPL-3.0-or-later
 * SPDX-FileCopyrightText: 2020 Free Software Foundation Europe <https://fsfe.org>
*/

/*
 * This script allows to build a carousel of pictures
 * It is being used on fsfe.org/index currently on "Or Community" section
*/

document.addEventListener('DOMContentLoaded', function () {
  var form = document.getElementById('booth-form');
  if (!form || !form.elements['formtime']) { return; }

  var field  = form.elements['formtime'];
  var opened = Date.now();

  form.addEventListener('submit', function () {
    field.value = String(Math.round((Date.now() - opened) / 1000));
  });
});
