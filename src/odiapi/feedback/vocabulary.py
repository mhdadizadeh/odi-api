"""Vocabularies shipped with the release: the only text a feedback bundle may contain besides tokens and
system information (ADR 0015).

Every word describes the general structure of ODI or of odiapi, never the content of a repository. A value read
on production that is not listed here leaves only as a token; its real text stays in the local report.
Sources: `docs/odi-model.md` and the seeded rows of the development repository (read 2026-10-13).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from odiapi.feedback.values import Word

COMPONENT_TYPES = (
    "AGGREGATE", "AGGREGATE11G", "CUBE", "DATASET", "DATASETX", "DATASTORE", "DIMENSION", "DISTINCT", "EXPRESSION",
    "FILE", "FILTER", "Flatten", "INPUTSIGNATURE", "JOIN", "Jagged", "LEVEL", "LOOKUP", "OUTPUTSIGNATURE", "PIVOT",
    "REUSABLEMAPPING", "SET", "SORTER", "SPLITTER", "SUBQUERYFILTER", "TABLEFUNCTION", "UNPIVOT",
)
ADAPTER_TYPES = (
    "IColumn", "IContext", "IDataStore", "IDataType", "IKey", "IKnowledgeModule", "ILogicalSchema", "IUserFunction",
    "IVariable",
)
TECHNOLOGIES = (
    "AMAZON_REDSHIFT", "ATTUNITY", "BEANSHELL", "BTRIEVE", "CASSANDRA", "COMPLEX_FILE", "DBASE", "DERBY", "EDQ",
    "FILE", "GENERIC_FILE", "GENERIC_SQL", "GOLDENGATE", "GROOVY", "HADOOP", "HBASE", "HDFS", "HIVE",
    "HYPERION_ESSBASE", "HYPERION_FINANCIAL_MANAGEMENT", "HYPERION_PLANNING", "HYPERSONIC_SQL", "IBM_DB2_400",
    "IBM_DB2_UDB", "INFORMIX", "INGRES", "INTERBASE", "JAVASCRIPT", "JAX_WS", "JMSQUEUE", "JMSTOPIC",
    "JMS_QUEUE_XML", "JMS_TOPIC_XML", "JYTHON", "KAFKA", "LDAP", "MICROSOFT_ACCESS", "MICROSOFT_EXCEL",
    "MICROSOFT_SQL_SERVER", "MONGODB", "MYSQL", "NETEZZA", "NETREXX", "OPERATING_SYSTEM", "ORACLE", "ORACLE_BAM",
    "ORACLE_BI", "ORACLE_BICS", "ORACLE_BIG_DATA_CLOUD", "ORACLE_ERP_CLOUD", "ORACLE_OBJECT_STORAGE", "ORACLE_SCS",
    "OWB_RUNTIME_REPOSITORY", "PARADOX", "PIG", "POSTGRESSQL", "PROGRESS", "REST_SERVICE", "SALESFORCE",
    "SALESFORCE_COM_DD", "SAPJCO", "SAP_ABAP", "SAS", "SOAP_WEB_SERVICE", "SPARK_PYTHON", "SUNOPSIS_API",
    "SUNOPSIS_ENGINE", "SYBASE_AS_ANYWHERE", "SYBASE_AS_ENTERPRISE", "SYBASE_AS_IQ", "TERADATA", "TIMESTEN", "TRINO",
    "UNIVERSE", "XML",
)
PROPERTY_NAMES = (
    "ACTIVE_INDICATOR", "CHECK_NOT_NULL_INDICATOR", "COMPONENT_CONTEXT", "CONVERSION_NEEDED",
    "DATASTORE_NODE_LOGICAL_SCHEMA", "DATASTORE_ORDER", "DEFAULT_JOIN", "DEFAULT_VALUE", "DERIVED_FROM",
    "DERIVED_JOINS", "EXECUTE_ON_HINT", "EXECUTION_CONTEXT", "EXTRA_FOR_SELF_JOIN", "FILTER_CONDITION",
    "GENERATE_ANSI", "HAVING", "INSERT_INDICATOR", "INTEGRATION_ERRORS_AS_PERCENTAGE_%", "INTEGRATION_TYPE",
    "JOIN_CONDITION", "JOIN_INPUT_ROLE", "JOIN_ORDER", "JOIN_SOURCE_ORDER", "JOIN_TYPE", "JOURNALIZED_DATA_FILTER",
    "JOURNALIZING_ENABLED", "KEY_INDICATOR", "LAST_COMPONENT_NAME", "LEFT", "LOGICAL_SCHEMA",
    "MANUAL GROUP BY CLAUSE", "MAXIMUM_NUMBER_OF_ERRORS_ALLOWED", "MODEL_OBJECT", "NODE_BOUND_DATASTORE",
    "NODE_FILTER_CONDITION", "NODE_IS_JOURNALIZED", "NODE_JOIN_CONDITION", "PARSED_TEXT", "PARTITION",
    "RECREATE_DERIVED_JOINS", "REUSABLE_MAPPING", "RIGHT", "SET OPERATION TYPE", "SHORTCUT_OBJECT",
    "SUBSELECT_ENABLED", "TECHNICAL_DESCRIPTION", "UD_1", "UD_10", "UD_2", "UD_3", "UD_4", "UD_5", "UD_6", "UD_7",
    "UD_8", "UD_9", "UPDATE_INDICATOR", "UPDATE_KEY",
)
PROCEDURE_TYPES = ("CK", "EK", "KI", "KL")
STEP_TYPES = ("M", "SE", "T", "V", "VD", "VE", "VS")
NODE_TYPES = ("B",)
DIRECTIONS = ("I", "O")
ANSWERS = tuple(f"H-{n:02d}" for n in range(1, 18)) + ("design-versus-scenario", "logic-outside-mappings",
                                                      "hive-column-identity", "pattern")
STATUS = ("ok", "unavailable", "error", "pass", "aborted", "unexpected_format")
DIALECTS = ("hive", "oracle", "mysql", "trino")
# Words of error messages of Python, PyMySQL and MySQL that say nothing about a repository.
ERROR_WORDS = tuple("""
    a access aborted all already an and any are argument arguments as at attribute bad be because been by bytes
    call can cannot check closed code column columns command connect connection could data database denied did
    directory disk does during empty encoding end error exceeded execution exist exists expected failed field
    file for format found from full gone got has have host in incorrect index input instead int integer
    interrupted invalid is it key killed limit line list lock lost manual many max maximum memory missing
    module more must mysql name named near no none not null object of on only open operation or out packet
    password permission query range read reading received refused required result right row rows select server
    session size space sql statement str string such syntax table tables than that the this time timed timeout
    to too transaction type unable unexpected unknown use user using value values version wait was while with
    wrong you your
""".split())
PRIVILEGES = (
    "ALL PRIVILEGES", "ALTER", "ALTER ROUTINE", "CREATE", "CREATE ROUTINE", "CREATE TABLESPACE",
    "CREATE TEMPORARY TABLES", "CREATE USER", "CREATE VIEW", "DELETE", "DROP", "EVENT", "EXECUTE", "FILE",
    "GRANT OPTION", "INDEX", "INSERT", "LOCK TABLES", "PROCESS", "REFERENCES", "RELOAD", "REPLICATION CLIENT",
    "REPLICATION SLAVE", "SELECT", "SHOW DATABASES", "SHOW VIEW", "SHUTDOWN", "SUPER", "TRIGGER", "UPDATE", "USAGE",
)
ERROR_CLASSES = ("OperationalError", "ProgrammingError", "InternalError", "DatabaseError", "InterfaceError",
                 "NotSupportedError", "RowLimitExceeded", "ReadOnlyViolation", "other")
PACKAGES = ("odiapi", "pymysql", "sqlglot", "pyyaml", "fastapi", "uvicorn", "starlette", "pydantic", "pip",
            "setuptools")


class Vocabularies:
    def __init__(self, saved_catalog: Mapping[str, Any], probe_names: Iterable[str]) -> None:
        tables = saved_catalog["tables"]
        self._sets: dict[str, frozenset[str]] = {
            "component_types": frozenset(COMPONENT_TYPES),
            "adapter_types": frozenset(ADAPTER_TYPES),
            "technologies": frozenset(TECHNOLOGIES),
            "property_names": frozenset(PROPERTY_NAMES),
            "procedure_types": frozenset(PROCEDURE_TYPES),
            "step_types": frozenset(STEP_TYPES),
            "node_types": frozenset(NODE_TYPES),
            "directions": frozenset(DIRECTIONS),
            "answers": frozenset(ANSWERS),
            "status": frozenset(STATUS),
            "dialects": frozenset(DIALECTS),
            "error_words": frozenset(ERROR_WORDS),
            "privileges": frozenset(PRIVILEGES),
            "error_classes": frozenset(ERROR_CLASSES),
            "packages": frozenset(PACKAGES),
            "probes": frozenset(probe_names),
            "odi_tables": frozenset(tables),
            "odi_columns": frozenset(f"{t}.{c['name']}" for t, spec in tables.items() for c in spec["columns"]),
        }

    def names(self) -> frozenset[str]:
        return frozenset(self._sets)

    def contains(self, vocabulary: str, value: object) -> bool:
        return isinstance(value, str) and value in self._sets[vocabulary]

    def word(self, vocabulary: str, value: object) -> Word | None:
        """The value as a word, or None when it is not in the vocabulary (the caller then uses a token)."""
        return Word(vocabulary, value) if self.contains(vocabulary, value) else None

    def find(self, value: str) -> Word | None:
        """The value as a word of the ODI vocabularies, whichever lists it (used for error messages)."""
        for name in ("odi_tables", "odi_columns", "component_types", "adapter_types", "technologies", "property_names"):
            if value in self._sets[name]:
                return Word(name, value)
        return None

    def all_words(self) -> frozenset[str]:
        return frozenset().union(*self._sets.values())
