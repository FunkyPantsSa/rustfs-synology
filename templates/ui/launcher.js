/* Resolve the NAS address from this browser, including IPv6 and remote DNS. */
(function () {
  'use strict';
  var message = document.getElementById('message');
  var link = document.getElementById('console-link');
  var settings = document.createElement('script');
  // Bypass cached settings after an upgrade or a manual port change + restart.
  settings.src = 'console-settings.js?t=' + Date.now();
  settings.onload = function () {
    var port = window.RUSTFS_CONSOLE_PORT;
    var protocol = window.RUSTFS_CONSOLE_PROTOCOL;
    if (!Number.isInteger(port) || port < 1 || port > 65535 ||
        (protocol !== 'http' && protocol !== 'https')) {
      message.textContent = '控制台端口配置无效，请重启 RustFS 套件后重试。';
      return;
    }
    var hostname = window.RUSTFS_CONSOLE_HOST || window.location.hostname;
    if (hostname.indexOf(':') !== -1 && hostname.charAt(0) !== '[') {
      hostname = '[' + hostname + ']';
    }
    // Use the service's configured protocol, independently of the DSM login.
    var destination = protocol + '://' + hostname + ':' + port + '/rustfs/console/';
    link.href = destination;
    link.hidden = false;
    message.textContent = '正在打开控制台；若未自动跳转，请点击下面的链接。';
    window.location.replace(destination);
  };
  settings.onerror = function () {
    message.textContent = '无法读取控制台端口，请重启 RustFS 套件并刷新 DSM 后重试。';
  };
  document.head.appendChild(settings);
}());
