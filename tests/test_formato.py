"""Formato de salida compartido por la CLI y la web (RNF-1.6, RNF-8.1)."""
import pytest

from canasta.formato import kilometros, nombre_cadena, nombre_sucursal, pesos
from canasta.models import Comercio


def test_pesos():
    assert pesos(1234.5) == "$1.234,50"


@pytest.mark.parametrize("cadena, nombre, esperado", [
    ("Hipermercado Carrefour", "Mar del Plata", "Hipermercado Carrefour Mar del Plata"),
    ("Toledo", "Toledo Constitución", "Toledo Constitución"),          # no repite la cadena
    # SEPA informa la bandera sola ("Market"): se muestra de quién es
    ("Market", "Mar del Plata Centro", "Carrefour Market Mar del Plata Centro"),
])
def test_nombre_sucursal(cadena, nombre, esperado):
    assert nombre_sucursal(Comercio("1-1-1", cadena, nombre)) == esperado


@pytest.mark.parametrize("cadena, esperado", [
    ("Market", "Carrefour Market"), ("Express", "Carrefour Express"), ("Vea", "Vea"),
])
def test_nombre_cadena(cadena, esperado):
    assert nombre_cadena(cadena) == esperado


def test_kilometros():
    assert kilometros(5.94) == "5,9 km" and kilometros(0.21) == "0,2 km" and kilometros(12) == "12,0 km"
