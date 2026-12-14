###############################################################################
# Functions for running the main loop of SOFTMAX-ADVERSARIAL algorithm.
# - logIteration: log the results of a single iteration
# - logResults: log the final results of the algorithm after completion
# - setTheta_withLambdas: set the Theta parameter based on the nominal solution using the full formula
# - setTheta: set the Theta parameter based on the nominal solution using the shortened formula
# - drsk_algoLoop: THE ALGORITHM WORKFLOW. Runs the main loop of the SOFTMAX-ADVERSARIAL algorithm
#
# Blake Sisson mbs2246@columbia.edu
# 12/14/2026
###############################################################################
import math
import time
from drsk_utils import breakexit
from drsk_solve import drsk_norm, drsk_solve_model, drsk_set_soln, drsk_check_soln
from drsk_boosting import drsk_evalPhi_greedy


def logIteration(log, x, cost, Phi_L, Phi_max, zerothresh=1e-8):
    """Log the results of a single iteration.
    
    Parameters
    ----------
    log : Log object
        The log object to write to.
    x : dict
        The solution vector as a dictionary of variable names to values.
    cost : float
        The cost associated with the solution.
    Phi_L : float
        The Phi_L variable value.
    Phi_max : float
        The value of Phi_max.
    """
    log.joint("  > Cost:    %g\n"%cost)
    log.joint("  > Phi_L:   %g\n"%Phi_L)
    log.joint("  > Phi_max: %g\n"%Phi_max)
    log.joint("  Solution:\n")
    count = 0
    for var_name, var_val in x.items():
        if math.fabs(var_val) > zerothresh:
            count += 0
            log.joint("    %s = %g\n"%(var_name, var_val))
            if count >= 20:
                log.joint("    ...\n")
                break

    log.joint("===============================================================\n\n")


def logResults(alldata, iteration, elapsed_time, stopping_flag):
    """Log the final results of the algorithm after completion.
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    iteration : int
        The number of iterations completed.
    elapsed_time : float
        The total elapsed time of the algorithm.
    stopping_flag : int
        Flag indicating the reason for convergence (0 = max iterations, 1 = relative tolerance, 2 = reduced Phi_max).
    
    
    Returns
    -------
    str
        A string summarizing the results of the algorithm.
    """
    log = alldata['log']
    result_str = ""

    result_str += "Algorithm FINISHED after %d iterations in %g seconds\n"%(iteration, elapsed_time)

    # Report convergence reason
    if stopping_flag == 0:
        result_str += " *** Maximum iterations reached ***\n"
    elif stopping_flag == 1:
        result_str += " *** Achieved relative tolerance ***\n"
    elif stopping_flag == 2:
        result_str += " *** Reduced Phi_max by sufficient amount ***\n"
    elif stopping_flag == 3:
        result_str += " *** Cuts stopped cutting ***\n"
    elif stopping_flag == -1:
        result_str += " *** Solver takes too long ***\n"
    else:
        result_str += " *** Unknown stopping reason (BUG) ***\n"

    # Report cost differential
    cost_initial = alldata['algo_data'][0]['cost']
    cost_final = alldata['algo_data'][iteration]['cost']
    cost_delta = (cost_final - cost_initial) / cost_initial
    result_str += " > Percent cost increase: %g\n"%cost_delta

    # Report Phi_max differential (special case: phi_max_initial = 0)
    Phi_max_initial = alldata['algo_data'][0]['Phi_max']
    Phi_max_final = alldata['algo_data'][iteration]['Phi_max']
    if Phi_max_initial < alldata['algo_data']['zerothresh']:
        result_str += " > Percent Phi_max decrease: Phi_max_initial is zero, so percent decrease is not meaningful.\n"
    else:
        Phi_max_delta = abs(Phi_max_final - Phi_max_initial) / Phi_max_initial
        result_str += " > Percent Phi_max decrease: %g\n"%Phi_max_delta
    
    # Log header
    headers = ['Iter', 'Cost', 'Phi_L', 'Phi_max', 'objval_est', 'objval_act', 'time']
    col_widths = [6, 12, 12, 12, 12, 12, 6]
    header_row = "".join(f"{headers[col]:<{col_widths[col]}}" for col in range(len(headers)))
    result_str += "%s\n"%header_row
    result_str += "-" * len(header_row) + "\n"

    # Log results per iteration
    for i in range(iteration + 1):
        cost = alldata['algo_data'][i]['cost']
        Phi_L = alldata['algo_data'][i]['Phi_L']
        Phi_max = alldata['algo_data'][i]['Phi_max']
        obj_val_est = cost + alldata['prob_data']['Theta'] * Phi_L
        obj_val_act = cost + alldata['prob_data']['Theta'] * Phi_max
        t = alldata['algo_data'][i]['time']
        row = [str(i), f"{cost:.6f}", f"{Phi_L:.6f}", f"{Phi_max:.6f}", f"{obj_val_est:.6f}", f"{obj_val_act:.6f}", f"{t:.2f}"]
        row_str = "".join(f"{row[col]:<{col_widths[col]}}" for col in range(len(headers)))
        result_str += "%s\n"%row_str

    log.joint(result_str)
    return result_str


def setTheta_withLambdas(alldata, cost_0, Phi_max_0):
    """Set the Theta parameter based on the nominal solution, using the full formula:
    (cost_0 / Phi_max_0) * (xi / (lam_hi - lam_lo)).
    Note: Phi_max_0 expected to be non-zero, otherwise the algorithm should have terminated.
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    cost_0 : float
        The cost associated with the nominal solution.
    Phi_max_0 : float
        The Phi_max value associated with the nominal solution.
    """
    log = alldata['log']
    lam_hi = alldata['prob_data']['lam_hi']
    lam_lo = alldata['prob_data']['lam_lo']
    xi = alldata['prob_data']['xi']
    alldata['prob_data']['Theta'] = ((abs(cost_0)) / (Phi_max_0)) * (xi / (lam_hi - lam_lo))
    log.joint('Set Theta to %g\n'%alldata['prob_data']['Theta'])


def setTheta(alldata, cost_0, Phi_max_0):
    """Set the Theta parameter based on the nominal solution, using the shortened formula:
    (cost_0 / Phi_max_0) * sqrt(xi)
    Note: Phi_max_0 expected to be non-zero, otherwise the algorithm should have terminated.
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    cost_0 : float
        The cost associated with the nominal solution.
    Phi_max_0 : float
        The Phi_max value associated with the nominal solution.
    """
    log = alldata['log']
    sqrt_xi = alldata['prob_data']['sqrt_xi']
    alldata['prob_data']['Theta'] = ((abs(cost_0)) / (Phi_max_0)) * sqrt_xi
    log.joint('Set Theta to %g\n'%alldata['prob_data']['Theta'])


def drsk_algoLoop(alldata):
    """Run the main loop of the SOFTMAX-ADVERSARIAL algorithm.
    
    Parameters
    ----------
    alldata : dict
        Dictionary of all data.
    
    Returns
    -------
    str
        A string summarizing the results of the algorithm.
    """
    retcode = 0
    log = alldata['log']
    relative_tol = alldata['algo_data']['tol']
    maxits = alldata['algo_data']['maxits']
    Phi_reduction_goal = alldata['algo_data']['PhiReduc']
    zerothresh = alldata['algo_data']['zerothresh']
    cut_method = alldata['cut_data']['cut_method']
    start_algo_time = time.time()

    # Record how algorithm terminates: 0 = reached maxit, 1 = converged, 2 = early convergence (reduced phi_max)
    stopping_flag = 0

    x = {}  # x is copy of, NOT reference to, soln_vector_dcit
    x.update(alldata['algo_data']['soln_vector_dict'])
    Phi_L = alldata['algo_data']['Phi_L']
    cost = alldata['algo_data']['cost']

    ###### Handle 0th iteration separately #######
    iteration = 0
    alldata['algo_data']['iteration'] = iteration
    alldata['algo_data'][iteration] = {}
    start_iter_time = time.time()

    # Solve
    if alldata['algo_data']['soln_provided']:
        # Set x to initial solution provided (should not need to clear)
        x.update(alldata['algo_data']['init_soln_dict'])
        # Tell ampl what initial solution is
        drsk_set_soln(alldata, alldata['algo_data']['init_soln_dict'])
        solvecode = 0
        if alldata['breakpoints']: breakexit('Set solution to the one provided')

    else:
        # Solve the master problem for optimal (x, Phi_L)
        solvecode =  drsk_solve_model(alldata)
        drsk_check_soln(alldata)
        if alldata['breakpoints']: breakexit('Solved master problem')

    # Boosting step: Evaluate Phi(x*) and get z
    Phi_max = drsk_evalPhi_greedy(alldata, x)
    if alldata['breakpoints']: breakexit('Completed boosting step: evaluated Phi and stored z')

    # Store iteration
    end_iter_time = time.time()
    alldata['algo_data'][iteration]['cost'] = cost
    alldata['algo_data'][iteration]['Phi_L'] = Phi_L
    alldata['algo_data'][iteration]['Phi_max'] = Phi_max
    alldata['algo_data'][iteration]['time'] = end_iter_time - start_iter_time

    # Log progress
    log.joint("Completed iteration %d\n"%iteration)
    logIteration(log, x, cost, Phi_L, Phi_max, zerothresh)
    if alldata['breakpoints']: breakexit('Iteration results')

    # Convergence check
    if Phi_max <= zerothresh or (Phi_max - Phi_L) / Phi_max <= relative_tol:
        log.joint("CONVERGED: achieved relative tolerance\n")
        stopping_flag = 1

    # Early convergence check
    if Phi_max <= Phi_reduction_goal * alldata['algo_data'][0]['Phi_max']:
        log.joint("CONVERGED: reduced Phi_max by sufficient amount\n")
        stopping_flag = 2

    # Terminate if solver takes too long
    if solvecode:
        log.joint("STOP: solver taking too long\n")
        stopping_flag = -1

    # Add cuts (if algorithm not done)
    if stopping_flag == 0:
        log.joint("Did NOT converge: add cut\n")
        max_violation = cut_method(alldata)
        if alldata['breakpoints']: breakexit('Computed cut. Run next iteration?')
        # Terminate if cuts don't cut
        if max_violation < zerothresh:
            stopping_flag = 3

    # If converged already, log and return
    if stopping_flag != 0:
        end_algo_time = time.time()
        elapsed_time = end_algo_time - start_algo_time
        return logResults(alldata, iteration, elapsed_time, stopping_flag)

    # Set Theta using nominal solution if Theta set to auto
    if alldata['prob_data']['autoTheta']:
        setTheta(alldata, cost, Phi_max)


    ###### Algorithm loop ######
    for iteration in range(1, maxits + 1):
        alldata['algo_data']['iteration'] = iteration
        alldata['algo_data'][iteration] = {}
        start_iter_time = time.time()

        # 4. Solve the master problem for optimal (x, Phi_L)
        solvecode =  drsk_solve_model(alldata)
        drsk_check_soln(alldata)
        norm_update_x = drsk_norm(alldata, x, alldata['algo_data']['soln_vector_dict'])
        x.update(alldata['algo_data']['soln_vector_dict'])
        Phi_L = alldata['algo_data']['Phi_L']
        cost = alldata['algo_data']['cost']
        if alldata['breakpoints']: breakexit('Solved master problem')

        # 5. Boosting step: Evaluate Phi(x*) and get z
        Phi_max = drsk_evalPhi_greedy(alldata, x)
        if alldata['breakpoints']: breakexit('Completed boosting step: evaluated Phi and stored z')

        # Store iteration
        end_iter_time = time.time()
        alldata['algo_data'][iteration]['cost'] = cost
        alldata['algo_data'][iteration]['Phi_L'] = Phi_L
        alldata['algo_data'][iteration]['Phi_max'] = Phi_max
        alldata['algo_data'][iteration]['time'] = end_iter_time - start_iter_time

        # Log progress
        log.joint("Completed iteration %d\n"%iteration)
        log.joint("Norm of update to nominal solution vector: %g\n"%norm_update_x)
        logIteration(log, x, cost, Phi_L, Phi_max, zerothresh)
        if alldata['breakpoints']: breakexit('Iteration results')

        # 6. Convergence check
        if Phi_max <= zerothresh or (Phi_max - Phi_L) / Phi_max <= relative_tol:
            log.joint("CONVERGED: achieved relative tolerance\n")
            stopping_flag = 1
            break

        # Early convergence check
        if Phi_max <= Phi_reduction_goal * alldata['algo_data'][0]['Phi_max']:
            log.joint("CONVERGED: reduced Phi_max by sufficient amount\n")
            stopping_flag = 2
            break

        # Terminate if solver takes too long
        if solvecode:
            log.joint("STOP: solver taking too long\n")
            stopping_flag = -1
            break

        # 9. Add cut
        log.joint("Did NOT converge: add cut\n")
        max_violation = cut_method(alldata)
        if alldata['breakpoints']: breakexit('Computed cut. Run next iteration?')
        # Terminate if cuts don't cut
        if max_violation < zerothresh:
            stopping_flag = 3
            break

    # Log results
    end_algo_time = time.time()
    elapsed_time = end_algo_time - start_algo_time
    return logResults(alldata, iteration, elapsed_time, stopping_flag)
