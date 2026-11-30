import {
  Content,
  Header,
  InfoCard,
  Page,
  Progress,
  ResponseErrorPanel,
} from '@backstage/core-components';
import {
  discoveryApiRef,
  fetchApiRef,
  useApi,
} from '@backstage/core-plugin-api';
import {
  Box,
  Button,
  Chip,
  Grid,
  makeStyles,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableRow,
  TextField,
  Typography,
} from '@material-ui/core';
import { useCallback, useEffect, useState } from 'react';

type Agente = {
  client_id: string | null;
  nombre: string;
  titulo?: string;
  nota?: string;
};
type Mcp = { nombre: string; scope: string; usa_internet: boolean };
type Excepcion = {
  agente: string;
  mcp: string;
  motivo?: string;
  aprobada?: string;
};
type Estado = {
  internet: 'permitido' | 'bloqueado';
  red_bloqueada: boolean;
  excepciones: Excepcion[];
  agentes: Agente[];
  mcps: Mcp[];
  version?: string;
};
type Decision = {
  cambio?: boolean;
  internet?: string;
  excepciones?: Excepcion[];
  agente?: string;
  mcp?: string;
  tool?: string;
  resultado?: string;
  motivos?: string[];
};

const useStyles = makeStyles(theme => ({
  estado: { fontSize: 32, fontWeight: 700, lineHeight: 1.1 },
  ok: { color: '#127a4a' },
  no: { color: '#b42318' },
  chipOk: { backgroundColor: '#e3f1ea', color: '#127a4a', fontWeight: 600 },
  chipNo: { backgroundColor: '#fdecea', color: '#b42318', fontWeight: 600 },
  chipAmb: { backgroundColor: '#fff4dc', color: '#8a5a00', fontWeight: 600 },
  capas: { display: 'flex', gap: theme.spacing(1), flexWrap: 'wrap', marginTop: theme.spacing(1) },
  fila: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: theme.spacing(2),
    flexWrap: 'wrap',
  },
  botonNo: { backgroundColor: '#b42318', color: '#fff', '&:hover': { backgroundColor: '#8f1c13' } },
  botonOk: { backgroundColor: '#127a4a', color: '#fff', '&:hover': { backgroundColor: '#0e5f3a' } },
  sub: { color: theme.palette.text.secondary, marginBottom: theme.spacing(1) },
}));

export const HarnessConsolaPage = () => {
  const clases = useStyles();
  const discovery = useApi(discoveryApiRef);
  const fetchApi = useApi(fetchApiRef);
  const [estado, setEstado] = useState<Estado>();
  const [decisiones, setDecisiones] = useState<Decision[]>([]);
  const [error, setError] = useState<Error>();
  const [ocupado, setOcupado] = useState(false);
  const [motivos, setMotivos] = useState<Record<string, string>>({});

  const llamar = useCallback(
    async (ruta: string, cuerpo?: object) => {
      const base = `${await discovery.getBaseUrl('proxy')}/harness-consola`;
      const r = await fetchApi.fetch(`${base}/${ruta}`, {
        method: cuerpo ? 'POST' : 'GET',
        headers: cuerpo ? { 'Content-Type': 'application/json' } : undefined,
        body: cuerpo ? JSON.stringify(cuerpo) : undefined,
      });
      if (!r.ok) throw new Error(`La consola respondió ${r.status}`);
      return r.json();
    },
    [discovery, fetchApi],
  );

  const cargar = useCallback(async () => {
    try {
      setEstado(await llamar('api/estado'));
      setError(undefined);
    } catch (e) {
      setError(e as Error);
    }
  }, [llamar]);

  const cargarDecisiones = useCallback(async () => {
    try {
      setDecisiones(await llamar('api/decisiones'));
    } catch {
      // la evidencia se reintenta en el siguiente ciclo
    }
  }, [llamar]);

  useEffect(() => {
    cargar();
    cargarDecisiones();
    const a = setInterval(cargarDecisiones, 5000);
    const b = setInterval(cargar, 15000);
    return () => {
      clearInterval(a);
      clearInterval(b);
    };
  }, [cargar, cargarDecisiones]);

  const cambiar = async (ruta: string, cuerpo: object) => {
    setOcupado(true);
    try {
      setEstado(await llamar(ruta, cuerpo));
      await cargarDecisiones();
    } catch (e) {
      setError(e as Error);
    } finally {
      setOcupado(false);
    }
  };

  if (error && !estado) return <ResponseErrorPanel error={error} />;
  if (!estado) return <Progress />;

  const bloqueado = estado.internet === 'bloqueado';
  const mcpsInternet = estado.mcps.filter(m => m.usa_internet);
  const conIdentidad = estado.agentes.filter(a => a.client_id);
  const nombre = (cid: string) =>
    estado.agentes.find(a => a.client_id === cid)?.titulo ?? cid;

  return (
    <Page themeId="tool">
      <Header
        title="Consola del harness externo"
        subtitle="Reglas de la organización para todos los agentes. Se aplican sin tocar el código ni la configuración de ningún agente."
      />
      <Content>
        <Grid container spacing={3}>
          <Grid item xs={12}>
            <InfoCard title="Uso de internet en la organización">
              <Typography variant="body2" className={clases.sub}>
                Bloquea en dos capas a la vez: el gateway de MCPs (OPA) niega los MCPs que salen a internet,
                y la red (Istio) corta la salida directa a internet de los agentes.
              </Typography>
              <Box className={clases.fila}>
                <Box>
                  <div className={`${clases.estado} ${bloqueado ? clases.no : clases.ok}`}>
                    {bloqueado ? 'Bloqueado' : 'Permitido'}
                  </div>
                  <div className={clases.capas}>
                    <Chip
                      size="small"
                      className={bloqueado ? clases.chipNo : clases.chipOk}
                      label={`OPA (MCPs): ${bloqueado ? 'bloquea los MCPs con internet' : 'permite'}`}
                    />
                    <Chip
                      size="small"
                      className={estado.red_bloqueada ? clases.chipNo : clases.chipOk}
                      label={`Red (Istio): ${estado.red_bloqueada ? 'salida cortada' : 'salida abierta'}`}
                    />
                    {bloqueado && estado.excepciones.length > 0 && (
                      <Chip
                        size="small"
                        className={clases.chipAmb}
                        label={`${estado.excepciones.length} excepción(es) activa(s)`}
                      />
                    )}
                  </div>
                </Box>
                <Button
                  variant="contained"
                  size="large"
                  disabled={ocupado}
                  className={bloqueado ? clases.botonOk : clases.botonNo}
                  onClick={() =>
                    cambiar('api/internet', { estado: bloqueado ? 'permitido' : 'bloqueado' })
                  }
                >
                  {ocupado ? 'Aplicando…' : bloqueado ? 'Permitir internet' : 'Bloquear internet'}
                </Button>
              </Box>
            </InfoCard>
          </Grid>

          <Grid item xs={12} md={7}>
            <InfoCard title="Excepciones aprobadas">
              <Typography variant="body2" className={clases.sub}>
                Con internet bloqueado, solo el agente con excepción puede usar ese MCP. La excepción es por agente y por MCP.
              </Typography>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Agente</TableCell>
                    <TableCell>MCP</TableCell>
                    <TableCell>Excepción</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {conIdentidad.flatMap(a =>
                    mcpsInternet.map(m => {
                      const clave = `${a.client_id}|${m.nombre}`;
                      const tiene = estado.excepciones.find(
                        x => x.agente === a.client_id && x.mcp === m.nombre,
                      );
                      return (
                        <TableRow key={clave}>
                          <TableCell>{a.titulo ?? a.nombre}</TableCell>
                          <TableCell>{m.nombre}</TableCell>
                          <TableCell>
                            {tiene ? (
                              <Box display="flex" alignItems="center" style={{ gap: 8 }} flexWrap="wrap">
                                <Chip size="small" className={clases.chipOk} label="Aprobada" />
                                <Typography variant="caption">{tiene.motivo}</Typography>
                                <Button
                                  size="small"
                                  variant="outlined"
                                  disabled={ocupado}
                                  onClick={() =>
                                    cambiar('api/excepciones', {
                                      agente: a.client_id,
                                      mcp: m.nombre,
                                      accion: 'quitar',
                                    })
                                  }
                                >
                                  Retirar
                                </Button>
                              </Box>
                            ) : (
                              <Box display="flex" alignItems="center" style={{ gap: 8 }}>
                                <TextField
                                  size="small"
                                  placeholder="Justificación"
                                  value={motivos[clave] ?? ''}
                                  onChange={e => setMotivos({ ...motivos, [clave]: e.target.value })}
                                />
                                <Button
                                  size="small"
                                  variant="outlined"
                                  color="primary"
                                  disabled={ocupado}
                                  onClick={() =>
                                    cambiar('api/excepciones', {
                                      agente: a.client_id,
                                      mcp: m.nombre,
                                      accion: 'agregar',
                                      motivo: motivos[clave] || 'Aprobada por la plataforma',
                                    })
                                  }
                                >
                                  Aprobar
                                </Button>
                              </Box>
                            )}
                          </TableCell>
                        </TableRow>
                      );
                    }),
                  )}
                </TableBody>
              </Table>
            </InfoCard>
          </Grid>

          <Grid item xs={12} md={5}>
            <InfoCard title="Agentes bajo el harness">
              <Typography variant="body2" className={clases.sub}>
                Lo que cada agente puede usar lo deciden su identidad y estas reglas, no su código.
              </Typography>
              <Table size="small">
                <TableBody>
                  {estado.agentes.map(a => (
                    <TableRow key={a.nombre}>
                      <TableCell>
                        <Typography variant="body2">{a.titulo ?? a.nombre}</Typography>
                        <Typography variant="caption" color="textSecondary">
                          {a.nombre}
                        </Typography>
                      </TableCell>
                      <TableCell>
                        <Typography variant="caption">
                          {a.client_id ? `Cognito · ${a.client_id}` : a.nota}
                        </Typography>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </InfoCard>
          </Grid>

          <Grid item xs={12}>
            <InfoCard title="Evidencia: últimas decisiones de la plataforma">
              <Typography variant="body2" className={clases.sub}>
                Cada llamada de un agente a un MCP queda decidida y registrada. Se actualiza cada 5 segundos.
              </Typography>
              <Table size="small">
                <TableHead>
                  <TableRow>
                    <TableCell>Resultado</TableCell>
                    <TableCell>Agente</TableCell>
                    <TableCell>MCP · herramienta</TableCell>
                    <TableCell>Motivo</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {decisiones.map((d, i) =>
                    d.cambio ? (
                      <TableRow key={i}>
                        <TableCell>
                          <Chip size="small" className={clases.chipAmb} label="Cambio de reglas" />
                        </TableCell>
                        <TableCell>Plataforma</TableCell>
                        <TableCell>—</TableCell>
                        <TableCell>
                          Internet: {d.internet} · excepciones:{' '}
                          {(d.excepciones ?? []).map(x => nombre(x.agente)).join(', ') || 'ninguna'}
                        </TableCell>
                      </TableRow>
                    ) : (
                      <TableRow key={i}>
                        <TableCell>
                          <Chip
                            size="small"
                            className={
                              d.resultado === 'allow'
                                ? clases.chipOk
                                : d.resultado === 'approval'
                                  ? clases.chipAmb
                                  : clases.chipNo
                            }
                            label={
                              d.resultado === 'allow'
                                ? 'Permitido'
                                : d.resultado === 'approval'
                                  ? 'Espera aprobación'
                                  : 'Negado'
                            }
                          />
                        </TableCell>
                        <TableCell>{d.agente ?? 'sin identidad'}</TableCell>
                        <TableCell>
                          {d.mcp} · {d.tool}
                        </TableCell>
                        <TableCell>{(d.motivos ?? []).join('; ') || 'Cumple las reglas'}</TableCell>
                      </TableRow>
                    ),
                  )}
                </TableBody>
              </Table>
            </InfoCard>
          </Grid>
        </Grid>
      </Content>
    </Page>
  );
};
