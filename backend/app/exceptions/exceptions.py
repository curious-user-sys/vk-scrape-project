# app/exceptions/exceptions.py
class VkScraperError(Exception):
    """Temel VK hata sınıfı."""

class VkAuthError(VkScraperError):
    """Yetkilendirme hatası (süresiz tekrar denenmez)."""

class VkNotFoundError(VkScraperError):
    """Kaynak bulunamadı, gizli veya silinmiş (tekrar denenmez)."""

class VkTransientError(VkScraperError):
    """Geçici ağ / rate-limit / sunucu hatası (sınırlı retry yapılır)."""   

class DuplicateSourceError(Exception):
    """Aynı VK kaynağı veritabanında zaten kayıtlı olduğunda fırlatılır."""
