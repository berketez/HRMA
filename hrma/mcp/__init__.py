"""HRMA'yı MCP (Model Context Protocol) sunucusu olarak açan ince katman.

Çalıştırma: ``python -m hrma.mcp [--port N]`` (stdio taşıması).

Bu paket HRMA'nın yerel HTTP API'sinin İNCE istemcisidir: motor
modüllerini çağırmaz, hesap mantığını kopyalamaz, yeni paket gerektirmez
(yalnız Python standart kitaplığı). Tasarım ve araştırma:
``docs/scofield/raw/OH/V308/mcp/`` (TASARIM.md, ARASTIRMA.md, ENVANTER.md).

Prototip durumundadır (V308 MCP-SUNUCU, 19 Kas 2026).
"""
