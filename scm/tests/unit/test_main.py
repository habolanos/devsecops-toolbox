"""
Tests unitarios para main.py - Launcher principal
"""

import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# Asegurar que scm está importable como paquete
sys.path.insert(0, str(Path(__file__).parent.parent.parent))


class TestLoadConfig:
    """Tests para la función load_config()."""

    @pytest.mark.unit
    def test_load_config_success(self, tmp_path, sample_config_data):
        """Test: Cargar configuración válida exitosamente."""
        from scm.main import load_config, _config
        
        # Limpiar cache
        import scm.main as main_module
        main_module._config = None
        
        # Crear archivo de config temporal
        config_path = tmp_path / "config.json"
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(sample_config_data, f)
        
        # Parchar la ruta del config
        with patch("scm.main.CONFIG_FILE", config_path):
            result = load_config()
        
        assert result is not None
        assert result["azdo"]["project"] == "test-project"
        assert result["gcp"]["project_id"] == "test-project-123"
        assert result["aws"]["region"] == "us-east-1"

    @pytest.mark.unit
    def test_load_config_file_not_exists(self):
        """Test: Retornar None cuando el archivo no existe."""
        from scm.main import load_config
        
        # Limpiar cache
        import scm.main as main_module
        main_module._config = None
        
        # Parchar con ruta inexistente
        with patch("scm.main.CONFIG_FILE", Path("/nonexistent/path/config.json")):
            result = load_config()
        
        assert result is None

    @pytest.mark.unit
    def test_load_config_invalid_json(self, tmp_path):
        """Test: Manejar JSON inválido correctamente."""
        from scm.main import load_config
        
        # Limpiar cache
        import scm.main as main_module
        main_module._config = None
        
        # Crear archivo con JSON inválido
        config_path = tmp_path / "config.json"
        config_path.write_text("{invalid json", encoding="utf-8")
        
        with patch("scm.main.CONFIG_FILE", config_path):
            result = load_config()
        
        assert result is None

    @pytest.mark.unit
    def test_load_config_uses_cache(self, tmp_path, sample_config_data):
        """Test: Usar cache en llamadas subsiguientes."""
        from scm.main import load_config
        
        # Limpiar cache
        import scm.main as main_module
        main_module._config = sample_config_data  # Simular cache
        
        # No debería intentar leer el archivo
        with patch("builtins.open") as mock_open:
            result = load_config()
            mock_open.assert_not_called()
        
        assert result == sample_config_data


class TestGetPlatformConfig:
    """Tests para get_platform_config()."""

    @pytest.mark.unit
    def test_get_azdo_config(self, sample_config_data):
        """Test: Obtener configuración de AZDO."""
        from scm.main import get_platform_config
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            result = get_platform_config("4")  # AZDO es "4"
        
        assert result is not None
        assert result["organization_url"] == "https://dev.azure.com/test-org"
        assert result["pat"] == "test-pat-token-12345"

    @pytest.mark.unit
    def test_get_gcp_config(self, sample_config_data):
        """Test: Obtener configuración de GCP."""
        from scm.main import get_platform_config
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            result = get_platform_config("1")  # GCP es "1"
        
        assert result is not None
        assert result["project_id"] == "test-project-123"
        assert result["region"] == "us-central1"

    @pytest.mark.unit
    def test_get_aws_config(self, sample_config_data):
        """Test: Obtener configuración de AWS."""
        from scm.main import get_platform_config
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            result = get_platform_config("3")  # AWS es "3"
        
        assert result is not None
        assert result["profile"] == "test-profile"
        assert result["region"] == "us-east-1"

    @pytest.mark.unit
    def test_get_config_no_config(self):
        """Test: Retornar None cuando no hay configuración."""
        from scm.main import get_platform_config
        
        with patch("scm.main.load_config", return_value=None):
            result = get_platform_config("1")
        
        assert result is None

    @pytest.mark.unit
    def test_get_config_invalid_key(self, sample_config_data):
        """Test: Retornar None para clave de plataforma inválida."""
        from scm.main import get_platform_config
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            result = get_platform_config("invalid")
        
        assert result is None


class TestIsPlatformConfigured:
    """Tests para is_platform_configured()."""

    @pytest.mark.unit
    def test_azdo_configured(self, sample_config_data):
        """Test: AZDO configurado correctamente."""
        from scm.main import is_platform_configured
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            result = is_platform_configured("4")  # AZDO es "4"
        
        assert result is True

    @pytest.mark.unit
    def test_azdo_not_configured_placeholder(self):
        """Test: AZDO no configurado (tiene placeholders)."""
        from scm.main import is_platform_configured
        
        config = {
            "azdo": {
                "enabled": True,
                "organization_url": "https://dev.azure.com/<TU_ORGANIZACION>",
                "pat": "<TU_PAT_TOKEN>"
            }
        }
        
        with patch("scm.main.load_config", return_value=config):
            result = is_platform_configured("4")  # AZDO es "4"
        
        assert result is False

    @pytest.mark.unit
    def test_azdo_disabled(self):
        """Test: AZDO deshabilitado."""
        from scm.main import is_platform_configured
        
        config = {
            "azdo": {
                "enabled": False,
                "organization_url": "https://dev.azure.com/test",
                "pat": "valid-token"
            }
        }
        
        with patch("scm.main.load_config", return_value=config):
            result = is_platform_configured("4")  # AZDO es "4"
        
        assert result is False

    @pytest.mark.unit
    def test_gcp_configured(self, sample_config_data):
        """Test: GCP configurado correctamente."""
        from scm.main import is_platform_configured
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            result = is_platform_configured("1")
        
        assert result is True

    @pytest.mark.unit
    def test_gcp_not_configured_placeholder(self):
        """Test: GCP no configurado (tiene placeholders)."""
        from scm.main import is_platform_configured
        
        config = {
            "gcp": {
                "enabled": True,
                "project_id": "<TU_PROJECT_ID>"
            }
        }
        
        with patch("scm.main.load_config", return_value=config):
            result = is_platform_configured("1")
        
        assert result is False

    @pytest.mark.unit
    def test_aws_configured_profile(self, sample_config_data):
        """Test: AWS configurado con profile."""
        from scm.main import is_platform_configured
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            result = is_platform_configured("3")
        
        assert result is True

    @pytest.mark.unit
    def test_aws_configured_keys(self):
        """Test: AWS configurado con access keys."""
        from scm.main import is_platform_configured
        
        config = {
            "aws": {
                "enabled": True,
                "credentials": {
                    "type": "keys",
                    "access_key_id": "AKIAIOSFODNN7EXAMPLE",
                    "secret_access_key": "secret123"
                }
            }
        }
        
        with patch("scm.main.load_config", return_value=config):
            result = is_platform_configured("3")
        
        assert result is True

    @pytest.mark.unit
    def test_aws_not_configured_missing_keys(self):
        """Test: AWS no configurado (faltan keys)."""
        from scm.main import is_platform_configured
        
        config = {
            "aws": {
                "enabled": True,
                "credentials": {
                    "type": "keys",
                    "access_key_id": "",
                    "secret_access_key": ""
                }
            }
        }
        
        with patch("scm.main.load_config", return_value=config):
            result = is_platform_configured("3")
        
        assert result is False


class TestPrepareEnvForPlatform:
    """Tests para prepare_env_for_platform()."""

    @pytest.mark.unit
    def test_prepare_azdo_env(self, sample_config_data, clean_env):
        """Test: Preparar variables de entorno para AZDO."""
        from scm.main import prepare_env_for_platform
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            env = prepare_env_for_platform("4")  # AZDO es "4"
        
        assert env["AZDO_ORG_URL"] == "https://dev.azure.com/test-org"
        assert env["AZDO_PROJECT"] == "test-project"
        assert env["AZDO_PAT"] == "test-pat-token-12345"
        assert env["AZDO_TIMEZONE"] == "America/Mazatlan"

    @pytest.mark.unit
    def test_prepare_gcp_env(self, sample_config_data, clean_env):
        """Test: Preparar variables de entorno para GCP."""
        from scm.main import prepare_env_for_platform
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            env = prepare_env_for_platform("1")
        
        assert env["GCP_PROJECT_ID"] == "test-project-123"
        assert env["GCP_REGION"] == "us-central1"
        assert env["CLOUDSDK_CORE_PROJECT"] == "test-project-123"
        assert env["GKE_CLUSTER_NAME"] == "test-cluster"

    @pytest.mark.unit
    def test_prepare_aws_env(self, sample_config_data, clean_env):
        """Test: Preparar variables de entorno para AWS."""
        from scm.main import prepare_env_for_platform
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            env = prepare_env_for_platform("3")
        
        assert env["AWS_PROFILE"] == "test-profile"
        assert env["AWS_REGION"] == "us-east-1"
        assert env["AWS_DEFAULT_REGION"] == "us-east-1"

    @pytest.mark.unit
    def test_prepare_env_with_global_settings(self, sample_config_data, clean_env):
        """Test: Incluir configuración global en variables de entorno."""
        from scm.main import prepare_env_for_platform
        
        sample_config_data["global"]["debug"] = True
        sample_config_data["global"]["verbose"] = True
        sample_config_data["global"]["output_dir"] = "custom_output"
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            env = prepare_env_for_platform("1")
        
        assert env["DEVSECOPS_DEBUG"] == "1"
        assert env["DEVSECOPS_VERBOSE"] == "1"
        assert Path(env["DEVSECOPS_OUTPUT_DIR"]).name == "custom_output"

    @pytest.mark.unit
    def test_prepare_env_with_proxy(self, sample_config_data, clean_env):
        """Test: Configurar variables de proxy."""
        from scm.main import prepare_env_for_platform
        
        sample_config_data["global"]["proxy"] = {
            "enabled": True,
            "http": "http://proxy.example.com:8080",
            "https": "https://proxy.example.com:8080",
            "no_proxy": ["localhost", "127.0.0.1", "internal.example.com"]
        }
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            env = prepare_env_for_platform("1")
        
        assert env["HTTP_PROXY"] == "http://proxy.example.com:8080"
        assert env["HTTPS_PROXY"] == "https://proxy.example.com:8080"
        assert env["NO_PROXY"] == "localhost,127.0.0.1,internal.example.com"

    @pytest.mark.unit
    def test_prepare_env_preserves_existing(self, sample_config_data):
        """Test: Preservar variables de entorno existentes."""
        from scm.main import prepare_env_for_platform
        
        # Establecer variable previa
        os.environ["PRE_EXISTING_VAR"] = "should_remain"
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            env = prepare_env_for_platform("1")
        
        assert env["PRE_EXISTING_VAR"] == "should_remain"


class TestGetConfigStatus:
    """Tests para get_config_status()."""

    @pytest.mark.unit
    def test_all_configured(self, sample_config_data):
        """Test: Todas las plataformas configuradas."""
        from scm.main import get_config_status
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            with patch("scm.main.is_platform_configured", return_value=True):
                result = get_config_status()
        
        assert result["1"] == "configured"
        assert result["2"] == "configured"
        assert result["3"] == "configured"

    @pytest.mark.unit
    def test_no_config(self):
        """Test: Sin archivo de configuración."""
        from scm.main import get_config_status
        
        with patch("scm.main.load_config", return_value=None):
            result = get_config_status()
        
        assert result["1"] == "no_config"
        assert result["2"] == "no_config"
        assert result["3"] == "no_config"

    @pytest.mark.unit
    def test_mixed_status(self, sample_config_data):
        """Test: Estado mixto de configuración."""
        from scm.main import get_config_status
        
        def mock_is_configured(key):
            return key == "1"  # Solo GCP configurado
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            with patch("scm.main.is_platform_configured", side_effect=mock_is_configured):
                result = get_config_status()
        
        assert result["1"] == "configured"
        assert result["2"] == "incomplete"
        assert result["3"] == "incomplete"


class TestLaunchPlatform:
    """Tests para launch_platform()."""

    @pytest.mark.unit
    def test_launch_configured_platform(self, sample_config_data, mock_subprocess_run):
        """Test: Lanzar plataforma configurada."""
        from scm.main import launch_platform
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            with patch("scm.main.is_platform_configured", return_value=True):
                with patch("scm.main.BASE_DIR", Path("/fake/path")):
                    with patch("builtins.input"):  # Mock input to avoid stdin issue
                        launch_platform("1")
        
        # El archivo no existe en la ruta fake, pero verificamos que se intentó ejecutar
        mock_subprocess_run.assert_not_called()  # No se llama porque el archivo no existe

    @pytest.mark.unit
    def test_exit_option(self):
        """Test: Opción de salida termina el programa."""
        from scm.main import launch_platform
        
        with pytest.raises(SystemExit) as exc_info:
            launch_platform("Q")
        
        assert exc_info.value.code == 0

    @pytest.mark.unit
    def test_invalid_platform(self):
        """Test: Plataforma inválida muestra error."""
        from scm.main import launch_platform
        
        # No debería lanzar excepción, solo mostrar mensaje
        launch_platform("999")
        # La función imprime mensaje de error y retorna


class TestShowConfigDetails:
    """Tests para show_config_details()."""

    @pytest.mark.unit
    def test_show_details_with_config(self, sample_config_data, capsys):
        """Test: Mostrar detalles con configuración existente."""
        from scm.main import show_config_details
        
        with patch("scm.main.load_config", return_value=sample_config_data):
            with patch("scm.main.is_platform_configured", return_value=True):
                with patch("builtins.input"):  # Mock input
                    show_config_details()
        
        captured = capsys.readouterr()
        # Verificar que se muestra información de configuración
        assert "Configuración" in captured.out or "GCP" in captured.out or "AZDO" in captured.out or "AWS" in captured.out

    @pytest.mark.unit
    def test_show_details_no_config(self, capsys):
        """Test: Mostrar detalles sin configuración."""
        from scm.main import show_config_details
        
        with patch("scm.main.load_config", return_value=None):
            with patch("builtins.input"):
                show_config_details()
        
        captured = capsys.readouterr()
        # Verificar mensaje de que no hay config
        assert "config.json" in captured.out.lower() or "No se encontró" in captured.out


class TestEdgeCases:
    """Tests para casos edge y manejo de errores."""

    @pytest.mark.unit
    def test_load_config_permission_error(self, tmp_path):
        """Test: Manejar error de permisos al leer config."""
        from scm.main import load_config
        
        import scm.main as main_module
        main_module._config = None
        
        config_path = tmp_path / "config.json"
        config_path.write_text('{"test": "data"}')
        
        with patch("scm.main.CONFIG_FILE", config_path):
            with patch("builtins.open", side_effect=PermissionError("Access denied")):
                result = load_config()
        
        assert result is None

    @pytest.mark.unit
    def test_unicode_in_config(self, tmp_path):
        """Test: Manejar caracteres unicode en configuración."""
        from scm.main import load_config
        
        import scm.main as main_module
        main_module._config = None
        
        config_with_unicode = {
            "azdo": {
                "organization_url": "https://dev.azure.com/测试组织",
                "project": "Proyecto Español Ñ"
            }
        }
        
        config_path = tmp_path / "config.json"
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(config_with_unicode, f, ensure_ascii=False)
        
        with patch("scm.main.CONFIG_FILE", config_path):
            result = load_config()
        
        assert result is not None
        assert "测试组织" in result["azdo"]["organization_url"]

    @pytest.mark.unit
    def test_empty_strings_in_config(self):
        """Test: Manejar strings vacíos en configuración."""
        from scm.main import is_platform_configured
        
        config = {
            "azdo": {
                "enabled": True,
                "organization_url": "",
                "pat": ""
            }
        }
        
        with patch("scm.main.load_config", return_value=config):
            result = is_platform_configured("2")
        
        assert result is False


class TestUIFunctions:
    """Tests para funciones de interfaz de usuario."""
    
    @pytest.mark.unit
    def test_clear_screen_windows(self):
        """Test: clear_screen en Windows."""
        from scm.main import clear_screen
        
        with patch("scm.main.platform.system", return_value="Windows"):
            with patch("os.system") as mock_system:
                clear_screen()
                mock_system.assert_called_once_with('cls')
    
    @pytest.mark.unit
    def test_clear_screen_unix(self):
        """Test: clear_screen en Unix/Linux."""
        from scm.main import clear_screen
        
        with patch("scm.main.platform.system", return_value="Linux"):
            with patch("os.system") as mock_system:
                clear_screen()
                mock_system.assert_called_once_with('clear')
    
    @pytest.mark.unit
    def test_print_header_fallback(self, capsys):
        """Test: print_header con fallback (sin Rich)."""
        from scm.main import print_header_fallback
        
        print_header_fallback()
        captured = capsys.readouterr()
        
        assert "DEVSECOPS TOOLBOX" in captured.out
        assert "=" in captured.out
    
    @pytest.mark.unit
    def test_print_menu_fallback(self, capsys):
        """Test: print_menu con fallback (sin Rich)."""
        from scm.main import print_menu_fallback
        
        print_menu_fallback()
        captured = capsys.readouterr()
        
        assert "Seleccione" in captured.out
        assert "GCP" in captured.out or "Azure" in captured.out
    
    @pytest.mark.unit
    def test_show_info_fallback(self, capsys):
        """Test: show_info con fallback (sin Rich)."""
        from scm.main import show_info
        
        with patch("builtins.input"):
            with patch("scm.main.RICH_AVAILABLE", False):
                show_info()
        
        captured = capsys.readouterr()
        assert "DevSecOps Toolbox" in captured.out or "Toolbox" in captured.out
    
    @pytest.mark.unit
    def test_show_config_details_fallback_no_config(self, capsys):
        """Test: show_config_details sin config (fallback)."""
        from scm.main import show_config_details
        
        with patch("scm.main.load_config", return_value=None):
            with patch("builtins.input"):
                with patch("scm.main.RICH_AVAILABLE", False):
                    show_config_details()
        
        captured = capsys.readouterr()
        assert "config.json" in captured.out.lower() or "No se encontró" in captured.out


class TestPlatformsConstant:
    """Tests para la constante PLATFORMS."""
    
    @pytest.mark.unit
    def test_platforms_has_required_keys(self):
        """Test: PLATFORMS contiene todas las claves requeridas."""
        from scm.main import PLATFORMS
        
        required_platforms = ["1", "2", "3", "4", "5", "Q"]
        for key in required_platforms:
            assert key in PLATFORMS
    
    @pytest.mark.unit
    def test_platform_structure(self):
        """Test: Cada plataforma tiene estructura correcta."""
        from scm.main import PLATFORMS
        
        required_fields = ["name", "short", "emoji", "color", "description", "status"]
        
        for key, platform in PLATFORMS.items():
            for field in required_fields:
                assert field in platform, f"Platform {key} missing field {field}"
    
    @pytest.mark.unit
    def test_exit_platform_has_no_path(self):
        """Test: Plataforma de salida no tiene path."""
        from scm.main import PLATFORMS
        
        assert PLATFORMS["Q"]["path"] is None
    
    @pytest.mark.unit
    def test_other_platforms_have_path(self):
        """Test: Otras plataformas tienen path."""
        from scm.main import PLATFORMS
        
        for key in ["1", "2", "3", "4", "5"]:
            assert PLATFORMS[key]["path"] is not None
            assert PLATFORMS[key]["path"].endswith(".py")


class TestStatusIndicators:
    """Tests para STATUS_INDICATORS."""
    
    @pytest.mark.unit
    def test_status_indicators_structure(self):
        """Test: STATUS_INDICATORS tiene estructura correcta."""
        from scm.main import STATUS_INDICATORS
        
        required_statuses = ["ready", "coming_soon", "error", "exit"]
        
        for status in required_statuses:
            assert status in STATUS_INDICATORS
            indicator = STATUS_INDICATORS[status]
            assert len(indicator) == 3  # emoji, color, text
            assert isinstance(indicator[0], str)  # emoji
            assert isinstance(indicator[1], str)  # color
            assert isinstance(indicator[2], str)  # text


class TestMetadata:
    """Tests para metadata del módulo."""
    
    @pytest.mark.unit
    def test_version_format(self):
        """Test: Versión tiene formato correcto."""
        from scm.main import __version__
        
        # Formato: X.Y.Z
        parts = __version__.split(".")
        assert len(parts) == 3
        for part in parts:
            assert part.isdigit()
    
    @pytest.mark.unit
    def test_author_not_empty(self):
        """Test: Author no está vacío."""
        from scm.main import __author__
        
        assert __author__
        assert len(__author__) > 0
    
    @pytest.mark.unit
    def test_description_not_empty(self):
        """Test: Description no está vacía."""
        from scm.main import __description__
        
        assert __description__
        assert len(__description__) > 0


class TestColorsClass:
    """Tests para la clase Colors."""
    
    @pytest.mark.unit
    def test_colors_has_required_attributes(self):
        """Test: Colors tiene todos los atributos requeridos."""
        from scm.main import Colors
        
        required_colors = ["HEADER", "BLUE", "CYAN", "GREEN", "WARNING", "FAIL", "ENDC", "BOLD"]
        
        for color in required_colors:
            assert hasattr(Colors, color)
            assert isinstance(getattr(Colors, color), str)
    
    @pytest.mark.unit
    def test_colors_are_ansi_codes(self):
        """Test: Colors contienen códigos ANSI válidos."""
        from scm.main import Colors
        
        # Los códigos ANSI comienzan con \033[
        for attr in ["HEADER", "BLUE", "CYAN", "GREEN", "WARNING", "FAIL", "BOLD"]:
            color_code = getattr(Colors, attr)
            assert color_code.startswith('\033[')
    
    @pytest.mark.unit
    def test_endc_resets_color(self):
        """Test: ENDC resetea el color."""
        from scm.main import Colors
        
        assert Colors.ENDC == '\033[0m'


class TestMainConstants:
    """Tests para constantes en main.py"""
    
    @pytest.mark.unit
    def test_platforms_constant_exists(self):
        """Test: PLATFORMS constante existe."""
        from scm.main import PLATFORMS
        
        assert PLATFORMS is not None
        assert isinstance(PLATFORMS, dict)
        assert len(PLATFORMS) > 0
    
    @pytest.mark.unit
    def test_status_indicators_constant_exists(self):
        """Test: STATUS_INDICATORS constante existe."""
        from scm.main import STATUS_INDICATORS
        
        assert STATUS_INDICATORS is not None
        assert isinstance(STATUS_INDICATORS, dict)
    
    @pytest.mark.unit
    def test_status_indicators_has_error(self):
        """Test: STATUS_INDICATORS contiene error."""
        from scm.main import STATUS_INDICATORS
        
        assert "error" in STATUS_INDICATORS
    
    @pytest.mark.unit
    def test_status_indicators_has_ready(self):
        """Test: STATUS_INDICATORS contiene ready."""
        from scm.main import STATUS_INDICATORS
        
        assert "ready" in STATUS_INDICATORS
    
    @pytest.mark.unit
    def test_platforms_has_items(self):
        """Test: PLATFORMS tiene al menos un item."""
        from scm.main import PLATFORMS
        
        # Verificar que hay al menos un platform
        assert len(PLATFORMS) > 0
        
        # Verificar que cada platform tiene estructura
        for key, value in PLATFORMS.items():
            assert isinstance(value, dict)
            assert "name" in value or "description" in value
    
    @pytest.mark.unit
    def test_status_indicators_values_are_tuples(self):
        """Test: STATUS_INDICATORS valores son tuplas."""
        from scm.main import STATUS_INDICATORS
        
        for key, value in STATUS_INDICATORS.items():
            assert isinstance(value, tuple)
            assert len(value) >= 2


class TestTuiDependency:
    """La TUI (interfaz mejorada) depende de `textual`: debe estar declarado
    en pyproject y auto-instalarse antes del import en _try_run_tui."""

    @pytest.mark.unit
    def test_pyproject_declares_textual(self):
        """textual debe ser dependencia del paquete (pip install .)."""
        import tomllib
        pyproject = Path(__file__).parent.parent.parent.parent / "pyproject.toml"
        data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        deps = data["project"]["dependencies"]
        assert any(d.startswith("textual") for d in deps), deps

    @pytest.mark.unit
    def test_ensure_textual_exists(self):
        from scm.main import _ensure_textual
        assert callable(_ensure_textual)

    @pytest.mark.unit
    def test_ensure_textual_returns_true_when_installed(self):
        """Con textual presente (env de tests) retorna True sin instalar."""
        pytest.importorskip("textual")
        from scm.main import _ensure_textual
        assert _ensure_textual() is True

    @pytest.mark.unit
    def test_try_run_tui_llama_ensure_textual(self):
        """_try_run_tui debe garantizar textual antes de importar la TUI."""
        import inspect
        from scm.main import _try_run_tui
        src = inspect.getsource(_try_run_tui)
        assert "_ensure_textual()" in src
        assert src.index("_ensure_textual()") < src.index("import ToolboxApp")

    @pytest.mark.unit
    def test_ensure_textual_reintenta_break_system_packages(self, monkeypatch):
        """PEP 668: si el pip install plano falla, reintenta con
        --user --break-system-packages (Ubuntu >=23.04 externally-managed)."""
        import subprocess
        from scm import main as scm_main
        monkeypatch.setitem(sys.modules, "textual", None)  # fuerza ImportError
        calls = []

        def _fake_check_call(args, **kw):
            calls.append(args)
            if "--break-system-packages" not in args:
                raise subprocess.CalledProcessError(1, args)

        monkeypatch.setattr(scm_main.subprocess, "check_call", _fake_check_call)
        assert scm_main._ensure_textual() is True
        assert len(calls) == 2
        assert "--user" in calls[1] and "--break-system-packages" in calls[1]

    @pytest.mark.unit
    def test_ensure_textual_falla_si_ambos_intentos_fallan(self, monkeypatch):
        """Si ningún intento de pip funciona retorna False (caída al clásico)."""
        import subprocess
        from scm import main as scm_main
        monkeypatch.setitem(sys.modules, "textual", None)
        calls = []

        def _always_fail(args, **kw):
            calls.append(args)
            raise subprocess.CalledProcessError(1, args)

        monkeypatch.setattr(scm_main.subprocess, "check_call", _always_fail)
        assert scm_main._ensure_textual() is False
        assert len(calls) == 2
